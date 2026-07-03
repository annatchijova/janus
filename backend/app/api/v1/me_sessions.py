"""
POST /api/v1/me/sessions — creación de sesión AUTENTICADA (historial personal).

Cierra el pendiente P1 de SECURITY_REVIEW.md: tras el fix H2, el demo
POST /sessions es estrictamente anónimo y NINGÚN camino creaba sesiones
identificadas — el perfil personal (GET /me/profile) quedaba siempre vacío y
el eje 4 del DIUCP (behavioral_consistency) no tenía continuidad longitudinal
(el historial por token se resetea con cada assignment).

Contrato de identidad:
  - La identidad sale EXCLUSIVAMENTE del JWT de Clerk (require_clerk_user).
    Nunca de un user_id del body — esa fue exactamente la fuga H2.
  - user_id = user.id, company_id = user.company_id, token_id = NULL
    (CHECK constraint token_xor_user).
  - A diferencia del flujo por token (UNIQUE token+case), un usuario PUEDE
    repetir un caso: la repetición a lo largo del tiempo es el punto del
    historial longitudinal (re-test trimestral).

Idempotencia: header opcional Idempotency-Key. El replay exige que la sesión
almacenada coincida en case_id Y user_id — un key ajeno no replica la sesión
de otro usuario (misma clase de binding que el fix H2 del demo).

behavioral_consistency: ventana de las últimas N sesiones scoreadas del
usuario (misma query y desempate por id que el resto del sistema — D1/D2).
"""
from __future__ import annotations

import hashlib
import json as json_module
import uuid
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.audit import chain_event_audit_hashes
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.consistency import compute_behavioral_consistency, N_SESSIONS_WINDOW
from ...core.context_graph import (
    ContextGraphSchemaError, ContextGraphVersionError, parse_context_graph,
)
from ...core.decision_trace import DecisionTrace
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.event_processing import normalize_events
from ...core.noise_model import SessionNoiseMetrics, compute_noise_metrics
from ...core.risk_tier import tier_from_diucp
from ...core.state_machine import apply_transition
from ...db import get_db
from ...telemetry import track
from ...models.event_audit import EventAuditLog, NormalizationStatus
from ...models.session import (
    DecisionPath, SessionEvent, SessionStatus, SimulationSession,
)
from ...models.user import User
from .clerk_auth import require_clerk_user
from .schemas import DiucpAxes, NoiseMetrics, RawEventIn, SessionCreateResponse

router = APIRouter(prefix="/me", tags=["me"])


class MeSessionRequest(BaseModel):
    """Input de POST /me/sessions. Sin user_id — la identidad es el JWT."""
    case_id: str
    decision_path: str
    events: list[RawEventIn] = Field(default_factory=list)


def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


def _noise_payload(noise: SessionNoiseMetrics) -> NoiseMetrics:
    return NoiseMetrics(
        total_events_received=noise.total_events_received,
        canonical_event_count=noise.canonical_event_count,
        invalid_event_count=noise.invalid_event_count,
        invalid_event_rate=noise.invalid_event_rate,
        session_truncated=noise.session_truncated,
        ui_dropoff_risk=noise.ui_dropoff_risk,
        missing_event_probability=noise.missing_event_probability,
        validity_flags=noise.validity_flags,
    )


def _response_from_session(
    s: SimulationSession, noise: SessionNoiseMetrics
) -> SessionCreateResponse:
    """Respuesta reconstruida desde una sesión persistida (replay/carrera)."""
    risk_tier = tier_from_diucp(s.diucp or Decimal("0"), config=DEFAULT_CONFIG)
    return SessionCreateResponse(
        session_id=str(s.id),
        case_id=s.case_id,
        diucp=DiucpAxes(
            verification_depth=s.verification_depth or 0,
            action_safety=s.action_safety or 0,
            context_sensitivity=str(s.context_sensitivity or "0"),
            behavioral_consistency=(
                str(s.behavioral_consistency)
                if s.behavioral_consistency is not None else None
            ),
            silent_system_failure=bool(s.silent_system_failure),
            diucp=str(s.diucp or "0"),
        ),
        behavioral_profile=s.behavioral_profile.value if s.behavioral_profile else "",
        risk_tier=risk_tier.value,
        trace_hash=s.trace_hash or "",
        engine_version=s.engine_version or "",
        invalid_event_count=noise.invalid_event_count,
        noise_metrics=_noise_payload(noise),
    )


async def _prior_consistency_for_user(
    db: AsyncSession, user_id: uuid.UUID
) -> Decimal | None:
    """Ventana de consistency del usuario — misma semántica que sim_sessions
    (filtro diucp IS NOT NULL en SQL antes del LIMIT, desempate por id)."""
    prior_result = await db.execute(
        select(SimulationSession.diucp)
        .where(
            SimulationSession.user_id == user_id,
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,
            ]),
            SimulationSession.diucp.is_not(None),
        )
        .order_by(SimulationSession.started_at.desc(), SimulationSession.id.desc())
        .limit(N_SESSIONS_WINDOW)
    )
    prior_scores = [
        Decimal(str(row)) for row in prior_result.scalars().all()
        if row is not None
    ]
    return compute_behavioral_consistency(
        prior_scores,
        reference_std=DEFAULT_CONFIG.consistency_reference_std,
    )


@router.post("/sessions", response_model=SessionCreateResponse, status_code=201)
async def create_my_session(
    body: MeSessionRequest,
    user: User = Depends(require_clerk_user),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> SessionCreateResponse:
    """
    Pipeline de scoring completo para una sesión del usuario autenticado.

    La sesión queda enlazada a la identidad del JWT (nunca del body) y
    alimenta el historial longitudinal de behavioral_consistency que se
    muestra en GET /me/profile y se inyecta en la próxima sesión.
    """
    # 1. Idempotencia — replay solo si coincide case_id Y user_id (binding H2)
    if idempotency_key is not None:
        existing = (await db.execute(
            select(SimulationSession).where(
                SimulationSession.idempotency_key == idempotency_key
            )
        )).scalar_one_or_none()
        if (
            existing is not None
            and existing.case_id == body.case_id
            and existing.user_id == user.id
        ):
            noise = await _noise_from_audit_logs(db, existing.id)
            return _response_from_session(existing, noise)

    # 2. Caso
    case = cases.get(body.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Case '{body.case_id}' not found.")

    # 3. decision_path válido
    if body.decision_path not in case.decision_tree and body.decision_path != "NONE":
        valid_paths = sorted(case.decision_tree.keys()) + ["NONE"]
        raise HTTPException(
            status_code=422,
            detail=f"decision_path '{body.decision_path}' is not a valid branch for case "
                   f"'{body.case_id}'. Valid: {valid_paths}",
        )

    # 4. context_graph
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{body.case_id}' has an invalid context_graph: {exc}",
        )

    # 5. Normalización de eventos
    strict_mode = settings.event_validation_mode == "strict"
    canonical_events, invalid_event_count, audit_entries = normalize_events(
        body.events, strict=strict_mode
    )

    # 6. context_snapshot_hash
    def _decimal_default(o: object) -> str:
        if isinstance(o, Decimal):
            return str(o)
        raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

    context_snapshot_hash = hashlib.sha256(
        json_module.dumps(
            case.context_graph_raw, sort_keys=True, ensure_ascii=False,
            default=_decimal_default,
        ).encode()
    ).hexdigest()

    # 7. Ramas de scoring + consistency del historial del usuario (identidad JWT)
    case_branches = case.to_scoring_branches()
    prior_consistency = await _prior_consistency_for_user(db, user.id)

    # 8. Noise metrics
    total_events_received = len(body.events)
    noise = compute_noise_metrics(
        session_id="",
        canonical_events=canonical_events,
        invalid_event_count=invalid_event_count,
        total_events_received=total_events_received,
    )

    # 9. DecisionTrace (scoring completo)
    session_id = uuid.uuid4()
    trace = DecisionTrace.build(
        session_id=session_id,
        case_id=case.case_id,
        case_hash=case.sha256,
        events=canonical_events,
        decision_path=body.decision_path,
        case_branches=case_branches,
        context_graph=context_graph,
        prior_consistency=prior_consistency,
        config=DEFAULT_CONFIG,
    )
    diucp_result = trace.axis_values
    risk_tier = tier_from_diucp(diucp_result.diucp, config=DEFAULT_CONFIG)

    try:
        decision_path_enum = DecisionPath(body.decision_path)
    except ValueError:
        decision_path_enum = DecisionPath.NONE

    # 10. Persistencia — identidad del JWT, atómica (SCORED o nada)
    session_record = SimulationSession(
        id=session_id,
        token_id=None,
        user_id=user.id,                 # identidad del JWT — nunca del body
        company_id=user.company_id,      # tenant del usuario
        case_id=case.case_id,
        case_hash=case.sha256,
        status=SessionStatus.SUBMITTED,
        decision_path=decision_path_enum,
        idempotency_key=idempotency_key,
        verification_depth=diucp_result.verification_depth,
        action_safety=diucp_result.action_safety,
        context_sensitivity=diucp_result.context_sensitivity,
        behavioral_consistency=diucp_result.behavioral_consistency,
        silent_system_failure=diucp_result.silent_system_failure,
        diucp=diucp_result.diucp,
        behavioral_profile=diucp_result.behavioral_profile,
        path_entropy=diucp_result.path_entropy,
        hesitation_count=diucp_result.hesitation_count,
        channel_switch_count=diucp_result.channel_switch_count,
        context_retrievals=diucp_result.context_retrievals,
        decoy_interaction=diucp_result.decoy_interaction,
        time_to_first_action_ms=diucp_result.time_to_first_action_ms,
        time_to_decision_ms=diucp_result.time_to_decision_ms,
        trace_hash=trace.trace_hash,
        config_hash=trace.config_hash,
        engine_version=trace.engine_version,
        trace_version=trace.trace_version,
    )
    try:
        async with db.begin_nested():
            db.add(session_record)
            await db.flush()

            for event in canonical_events:
                db.add(SessionEvent(
                    session_id=session_id,
                    event_type=event.event_type,
                    offset_ms=event.offset_ms,
                    payload=event.payload,
                ))

            # Hash chain por sesión — nace completa en esta transacción
            chain_hashes = chain_event_audit_hashes(
                session_id, audit_entries, context_snapshot_hash
            )
            for entry, (prev_hash, entry_hash, entry_hmac) in zip(audit_entries, chain_hashes):
                db.add(EventAuditLog(
                    session_id=session_id,
                    event_index=entry.event_index,
                    raw_event_type=entry.raw_event_type,
                    normalized_event_type=entry.normalized_event_type,
                    normalization_status=NormalizationStatus(entry.normalization_status),
                    payload_json=entry.payload,
                    offset_ms=entry.offset_ms,
                    context_snapshot_hash=context_snapshot_hash,
                    prev_hash=prev_hash,
                    entry_hash=entry_hash,
                    entry_hmac=entry_hmac,
                ))

            apply_transition(session_record, SessionStatus.SCORED)

    except IntegrityError:
        # UNIQUE(idempotency_key) — carrera concurrente. Replay con binding.
        if idempotency_key is not None:
            existing = (await db.execute(
                select(SimulationSession).where(
                    SimulationSession.idempotency_key == idempotency_key
                )
            )).scalar_one_or_none()
            if (
                existing is not None
                and existing.case_id == body.case_id
                and existing.user_id == user.id
            ):
                race_noise = await _noise_from_audit_logs(db, existing.id)
                return _response_from_session(existing, race_noise)
        raise HTTPException(status_code=409, detail="Conflict")

    await db.commit()

    # Telemetría de negocio sin PII (tenant, nunca la persona ni su score).
    track("session.scored", company_id=user.company_id, properties={
        "flow": "authenticated", "case_id": case.case_id,
    })

    return SessionCreateResponse(
        session_id=str(session_id),
        case_id=case.case_id,
        diucp=DiucpAxes(
            verification_depth=diucp_result.verification_depth,
            action_safety=diucp_result.action_safety,
            context_sensitivity=str(diucp_result.context_sensitivity),
            behavioral_consistency=(
                str(diucp_result.behavioral_consistency)
                if diucp_result.behavioral_consistency is not None else None
            ),
            silent_system_failure=diucp_result.silent_system_failure,
            diucp=str(diucp_result.diucp),
        ),
        behavioral_profile=diucp_result.behavioral_profile.value,
        risk_tier=risk_tier.value,
        trace_hash=trace.trace_hash,
        engine_version=trace.engine_version,
        invalid_event_count=invalid_event_count,
        noise_metrics=_noise_payload(noise),
    )


async def _noise_from_audit_logs(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionNoiseMetrics:
    """Reconstruye noise metrics desde EventAuditLog (para replays)."""
    from .sessions import _noise_from_audit_logs as _shared
    return await _shared(db, session_id)
