"""
Agregación SQL de métricas de un assignment — compartida por insights y org-report.

No es un router: es la única fuente de las queries de agregación, para que
GET /assignments/{id}/insights y GET /assignments/{id}/org-report no dupliquen
lógica ni puedan divergir en sus números.

PRIVACIDAD: todas las queries agregan por cohorte. Ningún resultado contiene
token_id ni user_id. La guardia de cohorte mínima se aplica acá: si
sessions_scored < cohort_min, las métricas vuelven vacías. Además, la
guardia de intersección de cohortes (core/cohort_privacy.py) se aplica acá:
si esta cohorte, comparada contra otro assignment ya liberado de la misma
empresa, dejaría a un grupo chico identificable por resta, las métricas
también vuelven vacías (`privacy_hold=True`) aunque el mínimo se cumpla.

CONTRATO DE TIPOS: AVG() del DB se convierte a Decimal (nunca float en el
resultado). Conteos son int.
"""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import Integer, cast, func, select
from sqlalchemy import case as sa_case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.cohort_privacy import check_cohort_overlap
from ...core.org_metrics import AssignmentMetrics, CaseMetrics, rate
from ...models.released_cohort_report import ReleasedCohortReport
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession
from ...models.simulation_token import SimulationToken

_SCORED_STATUSES = [
    SessionStatus.SCORED,
    SessionStatus.REPORTED,
    SessionStatus.COMPLETED,
]


def cohort_population(stmt, token_subq):
    """Toda sesión recibida de la cohorte, puntuable o no."""
    return (
        stmt
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
    )


def scorable_population(stmt, token_subq):
    """Sesiones elegibles para cualquier tasa: el branch se pudo nombrar.

    Una sesión cuyo branch quedó indecidible no puede entrar en un denominador
    — el caso no distingue esa conducta, y elegir una rama le atribuiría un
    perfil por el orden de las claves de un JSON. Se cuentan aparte en
    AssignmentMetrics.sessions_excluded_ambiguous para que la exclusión sea
    visible. Ver core/branch_resolution.py.

    Está a nivel de módulo, y no como closure, para que la regla sea una cosa
    nombrable y testeable en vez de un detalle enterrado en una función de 300
    líneas.
    """
    return cohort_population(stmt, token_subq).where(
        SimulationSession.branch_ambiguity.is_(None)
    )


def _to_decimal(val: object, default: str = "0") -> Decimal:
    """Convierte avg() de SQLAlchemy a Decimal. Nunca float en el resultado."""
    if val is None:
        return Decimal(default)
    return Decimal(str(val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _tier_case(col):
    """SQLAlchemy CASE para clasificar diucp → risk tier en la query."""
    return sa_case(
        (col >= float(settings.risk_tier_resilient_threshold), "RESILIENT"),
        (col >= float(settings.risk_tier_observant_threshold), "OBSERVANT"),
        (col >= float(settings.risk_tier_uncertain_threshold), "UNCERTAIN"),
        else_="REQUIRES_TRAINING",
    )


async def collect_assignment_metrics(
    db: AsyncSession,
    assignment_id: uuid.UUID,
    company_id: uuid.UUID,
) -> AssignmentMetrics:
    """
    Corre todas las queries de agregación para un assignment.

    Aplica la guardia de cohorte: si sessions_scored < settings.cohort_min_size,
    retorna solo los contadores de participación (resto vacío/cero).

    Aplica también la guardia de intersección (core/cohort_privacy.py): si
    esta cohorte casi-coincide con la de otro assignment ya liberado de la
    misma empresa, retorna privacy_hold=True con el resto vacío/cero, y NO
    registra el release (para no consolidar el estado bloqueado como si
    fuera válido). Si pasa ambas guardias, registra (upsert) esta cohorte
    como la última liberada para este assignment.

    company_id: la empresa scoped del caller (ya verificada contra el JWT
    en el router) — necesaria acá para comparar solo contra otros
    assignments de la MISMA empresa.
    """
    token_subq = (
        select(SimulationToken.token)
        .where(SimulationToken.assignment_id == assignment_id)
        .scalar_subquery()
    )

    def _cohort_filter(stmt):
        return cohort_population(stmt, token_subq)

    def _scored_filter(stmt):
        return scorable_population(stmt, token_subq)

    # ── Participación ────────────────────────────────────────────────────────
    tokens_issued = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == assignment_id)
    ) or 0

    tokens_redeemed = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == assignment_id)
        .where(SimulationToken.redeemed_at.is_not(None))
    ) or 0

    tokens_completed = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == assignment_id)
        .where(SimulationToken.completed_at.is_not(None))
    ) or 0

    sessions_scored = await db.scalar(
        _scored_filter(select(func.count(SimulationSession.id)))
    ) or 0

    sessions_excluded_ambiguous = await db.scalar(
        _cohort_filter(select(func.count(SimulationSession.id)))
        .where(SimulationSession.branch_ambiguity.is_not(None))
    ) or 0

    # ── Guardia de privacidad: cohorte chica ─────────────────────────────────
    cohort_min = settings.cohort_min_size
    if sessions_scored < cohort_min:
        return AssignmentMetrics(
            tokens_issued=tokens_issued,
            tokens_redeemed=tokens_redeemed,
            tokens_completed=tokens_completed,
            sessions_scored=sessions_scored,
            sessions_excluded_ambiguous=sessions_excluded_ambiguous,
            cohort_meets_minimum=False,
            cohort_min_size=cohort_min,
        )

    # ── Guardia de privacidad: intersección con otra cohorte de la empresa ──
    session_id_rows = (await db.execute(
        _scored_filter(select(SimulationSession.id))
    )).scalars().all()
    new_session_ids = {str(sid) for sid in session_id_rows}

    prior_rows = (await db.execute(
        select(ReleasedCohortReport.assignment_id, ReleasedCohortReport.session_ids)
        .where(ReleasedCohortReport.company_id == company_id)
        .where(ReleasedCohortReport.assignment_id != assignment_id)
    )).all()
    previous_releases = [
        (str(row.assignment_id), set(row.session_ids)) for row in prior_rows
    ]

    overlap = check_cohort_overlap(new_session_ids, previous_releases, cohort_min)
    if overlap.blocked:
        return AssignmentMetrics(
            tokens_issued=tokens_issued,
            tokens_redeemed=tokens_redeemed,
            tokens_completed=tokens_completed,
            sessions_scored=sessions_scored,
            sessions_excluded_ambiguous=sessions_excluded_ambiguous,
            cohort_meets_minimum=True,
            cohort_min_size=cohort_min,
            privacy_hold=True,
            privacy_hold_reason=(
                "Esta cohorte comparte casi todos sus participantes con otra "
                "evaluación ya reportada de esta empresa "
                f"(assignment {overlap.conflicting_assignment_id}, diferencia "
                f"de {overlap.overlap_diff_size} sesión(es)). Mostrar sus "
                "métricas permitiría identificar a una persona específica por "
                "resta entre ambos reportes."
            ),
        )

    # Guardias superadas: registrar esta cohorte como la última liberada
    # para este assignment (upsert — una fila por assignment).
    await db.execute(
        pg_insert(ReleasedCohortReport)
        .values(
            id=uuid.uuid4(),
            company_id=company_id,
            assignment_id=assignment_id,
            session_ids=sorted(new_session_ids),
        )
        .on_conflict_do_update(
            index_elements=[ReleasedCohortReport.assignment_id],
            set_={
                "session_ids": sorted(new_session_ids),
                "updated_at": func.now(),
            },
        )
    )
    await db.commit()

    # ── Distribución de perfiles ─────────────────────────────────────────────
    profile_rows = (await db.execute(
        _scored_filter(
            select(SimulationSession.behavioral_profile, func.count().label("n"))
        )
        .where(SimulationSession.behavioral_profile.is_not(None))
        .group_by(SimulationSession.behavioral_profile)
    )).all()

    profile_distribution: dict[str, int] = {
        row.behavioral_profile.value: row.n
        for row in profile_rows
        if row.behavioral_profile is not None
    }

    # ── Distribución de risk tiers ───────────────────────────────────────────
    tier_rows = (await db.execute(
        _scored_filter(
            select(
                _tier_case(SimulationSession.diucp).label("tier"),
                func.count().label("n"),
            )
        )
        .where(SimulationSession.diucp.is_not(None))
        .group_by("tier")
    )).all()

    risk_tier_distribution: dict[str, int] = {row.tier: row.n for row in tier_rows}

    # ── Distribución de verification_depth (0–4) ─────────────────────────────
    vd_rows = (await db.execute(
        _scored_filter(
            select(
                cast(SimulationSession.verification_depth, Integer).label("vd"),
                func.count().label("n"),
            )
        )
        .where(SimulationSession.verification_depth.is_not(None))
        .group_by("vd")
    )).all()

    verification_depth_distribution: dict[int, int] = {
        int(row.vd): row.n for row in vd_rows
    }

    # ── Promedios globales ───────────────────────────────────────────────────
    avg_row = (await db.execute(
        _scored_filter(
            select(
                func.avg(SimulationSession.diucp).label("diucp"),
                func.avg(
                    cast(SimulationSession.verification_depth, Integer)
                ).label("vd"),
                func.avg(
                    cast(SimulationSession.action_safety, Integer)
                ).label("asafe"),
                func.avg(SimulationSession.context_sensitivity).label("csens"),
                func.avg(SimulationSession.path_entropy).label("entropy"),
                func.avg(SimulationSession.time_to_first_action_ms).label("tffa"),
                func.avg(SimulationSession.time_to_decision_ms).label("ttd"),
            )
        )
    )).one()

    # ── Brecha de silencio ───────────────────────────────────────────────────
    silence_gap_count = await db.scalar(
        _scored_filter(select(func.count()))
        .where(SimulationSession.silent_system_failure.is_(True))
    ) or 0

    # ── Desglose por caso ────────────────────────────────────────────────────
    case_rows = (await db.execute(
        _scored_filter(
            select(
                SimulationSession.case_id,
                SimulationSession.behavioral_profile,
                func.count().label("n"),
                func.avg(SimulationSession.diucp).label("avg_diucp"),
                func.sum(
                    cast(SimulationSession.silent_system_failure, Integer)
                ).label("silence_count"),
            )
        )
        .group_by(SimulationSession.case_id, SimulationSession.behavioral_profile)
        .order_by(SimulationSession.case_id)
    )).all()

    case_map: dict[str, dict] = {}
    for row in case_rows:
        cid = row.case_id
        if cid not in case_map:
            case_map[cid] = {
                "profile_distribution": {},
                "total": 0,
                "avg_diucp_sum": Decimal("0"),
                "avg_diucp_n": 0,
                "silence_count": 0,
            }
        profile_label = (
            row.behavioral_profile.value if row.behavioral_profile else "UNKNOWN"
        )
        case_map[cid]["profile_distribution"][profile_label] = row.n
        case_map[cid]["total"] += row.n
        if row.avg_diucp is not None:
            case_map[cid]["avg_diucp_sum"] += _to_decimal(row.avg_diucp) * row.n
            case_map[cid]["avg_diucp_n"] += row.n
        case_map[cid]["silence_count"] += (row.silence_count or 0)

    case_metrics: list[CaseMetrics] = []
    for cid, data in case_map.items():
        total = data["total"]
        comprometido = data["profile_distribution"].get(
            BehavioralProfile.COMPROMETIDO.value, 0
        )
        over_reaction = data["profile_distribution"].get(
            BehavioralProfile.SOBRE_REACCION.value, 0
        )
        case_avg_diucp = (
            (data["avg_diucp_sum"] / data["avg_diucp_n"]).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            if data["avg_diucp_n"] > 0
            else Decimal("0")
        )
        case_metrics.append(CaseMetrics(
            case_id=cid,
            sessions_count=total,
            profile_distribution=data["profile_distribution"],
            avg_diucp=case_avg_diucp,
            fall_rate=rate(comprometido, total),
            over_reaction_rate=rate(over_reaction, total),
            silence_gap_count=data["silence_count"],
            silence_gap_rate=rate(data["silence_count"], total),
        ))

    case_metrics.sort(key=lambda c: c.fall_rate, reverse=True)

    return AssignmentMetrics(
        tokens_issued=tokens_issued,
        tokens_redeemed=tokens_redeemed,
        tokens_completed=tokens_completed,
        sessions_scored=sessions_scored,
        sessions_excluded_ambiguous=sessions_excluded_ambiguous,
        cohort_meets_minimum=True,
        cohort_min_size=cohort_min,
        profile_distribution=profile_distribution,
        risk_tier_distribution=risk_tier_distribution,
        verification_depth_distribution=verification_depth_distribution,
        avg_diucp=_to_decimal(avg_row.diucp),
        avg_verification_depth=_to_decimal(avg_row.vd),
        avg_action_safety=_to_decimal(avg_row.asafe),
        avg_context_sensitivity=_to_decimal(avg_row.csens),
        avg_path_entropy=_to_decimal(avg_row.entropy),
        avg_time_to_first_action_ms=_to_decimal(avg_row.tffa),
        avg_time_to_decision_ms=_to_decimal(avg_row.ttd),
        silence_gap_count=silence_gap_count,
        silence_gap_rate=rate(silence_gap_count, sessions_scored),
        case_metrics=case_metrics,
    )
