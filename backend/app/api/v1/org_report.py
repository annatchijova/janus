"""
GET /api/v1/assignments/{assignment_id}/org-report

Reporte organizacional narrado — métricas agregadas + narrativa LLM (Gemini).

Contrato de separación (idéntico al reporte individual):
  - Las métricas las calcula assignment_metrics.py (SQL determinista).
  - Los contextos por sección los construye core/org_narrative.py (determinista).
  - El LLM SOLO parafrasea esos contextos. No puede cambiar números ni
    conclusiones. Si el LLM falla o no está configurado, el reporte entrega
    el contexto estructurado tal cual (degradación silenciosa).

PRIVACIDAD:
  - Guardia de cohorte mínima (settings.cohort_min_size): sin narrativa ni
    métricas si la cohorte es chica. El HR ve cuánta participación falta, no quién.
  - Guardia de intersección de cohortes (core/cohort_privacy.py): sin
    narrativa ni métricas si esta cohorte casi-coincide con la de otro
    assignment ya liberado de la misma empresa (privacy_hold=True) — evita
    de-anonimizar a una persona por resta entre dos reportes que, cada uno
    por separado, cumplen la cohorte mínima.
  - Cero datos individuales: ni token_id, ni tiempos por sesión, ni nada
    que permita reconstruir quién decidió qué.
  - forbidden_words bloquean lenguaje de culpa o juicio de capacidad en la
    narrativa (lista ampliada con sinónimos comunes — ver org_narrative.py;
    cobertura léxica, no semántica); el emphasis ancla el framing
    proceso-no-personas.

El texto narrado es un borrador para revisión humana antes de compartirse.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.pdf_render import PdfRenderUnavailable, render_org_report_pdf
from ...core.org_narrative import (
    ORG_EMPHASIS_EN,
    ORG_EMPHASIS_ES,
    ORG_FORBIDDEN_WORDS,
    OrgSectionContext,
    build_org_sections,
)
from ...db import get_db
from ...telemetry import track
from ...llm import generate_narrative
from ...llm.dispatcher import REPORT_PROMPT_VERSION
from ...models.assignment import Assignment
from ...models.company import Company
from ...rate_limit import limiter
from .assignment_metrics import collect_assignment_metrics
from .clerk_auth import require_org_admin
from .schemas import ReportSection

router = APIRouter(prefix="/assignments", tags=["insights"])

PRIVACY_NOTE_ES = (
    "Este reporte contiene exclusivamente métricas agregadas de cohorte. "
    "No identifica participantes y no debe usarse para evaluar desempeño individual."
)
PRIVACY_NOTE_EN = (
    "This report contains cohort-level aggregate metrics only. "
    "It does not identify participants and must not be used to evaluate "
    "individual performance."
)
PRIVACY_NOTE = {"es": PRIVACY_NOTE_ES, "en": PRIVACY_NOTE_EN}


# ─── Schemas ─────────────────────────────────────────────────────────────────

class OrgCaseMetrics(BaseModel):
    case_id: str
    sessions_count: int
    profile_distribution: dict[str, int]
    avg_diucp: str               # Decimal como string
    fall_rate: str
    over_reaction_rate: str
    silence_gap_count: int
    silence_gap_rate: str
    pressure_vectors: list[str]  # metadata del caso, no de participantes


class OrgMetricsBlock(BaseModel):
    # Participación
    tokens_issued: int
    tokens_redeemed: int
    tokens_completed: int
    sessions_scored: int
    # Excluidas del denominador por branch indecidible; ver core/branch_resolution.
    sessions_excluded_ambiguous: int = 0

    # Distribuciones — vacías si cohort_meets_minimum=False
    profile_distribution: dict[str, int]
    risk_tier_distribution: dict[str, int]
    verification_depth_distribution: dict[int, int]

    # Tasas por perfil (Decimal como string, 0.0000–1.0000)
    fall_rate: str
    verified_rate: str
    over_reaction_rate: str
    paralysis_rate: str
    silent_correct_rate: str
    unverified_action_rate: str

    # Promedios de ejes
    avg_diucp: str
    avg_verification_depth: str
    avg_action_safety: str
    avg_context_sensitivity: str
    avg_path_entropy: str
    avg_time_to_first_action_ms: str
    avg_time_to_decision_ms: str

    # Brecha de silencio
    silence_gap_count: int
    silence_gap_rate: str

    # Desglose por caso
    case_metrics: list[OrgCaseMetrics]


class OrgReportResponse(BaseModel):
    assignment_id: str
    assignment_name: str
    generated_at: str            # ISO 8601 UTC

    # Guardia de privacidad — cohorte chica
    cohort_meets_minimum: bool
    cohort_min_size: int

    # Guardia de privacidad — intersección con otra cohorte de la empresa
    privacy_hold: bool = False
    privacy_hold_reason: str | None = None

    metrics: OrgMetricsBlock | None      # None si no alcanza el mínimo o hay privacy_hold
    narrative: dict[str, ReportSection]  # section_1..section_5; vacío en esos mismos casos

    narrative_backend: str       # "gemini" | "claude" | "ollama" | "fallback"
    report_prompt_version: str
    privacy_note: str            # ES (campo histórico, se mantiene por compatibilidad)
    privacy_note_en: str = PRIVACY_NOTE_EN  # equivalente EN para exportaciones bilingües


# ─── Dependencias ────────────────────────────────────────────────────────────

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _case_pressure_vectors(case: JanusCase | None) -> list[str]:
    """Vectores de presión declarados en el context_graph del caso."""
    if case is None:
        return []
    urgency = case.context_graph_raw.get("urgency") or {}
    vectors = urgency.get("pressure_vectors") or []
    if vectors:
        return [str(v) for v in vectors]
    # Fallback: vectores semióticos de la metadata del caso.
    return list(case.metadata.vectors or [])


async def _narrate_sections(
    contexts: list[OrgSectionContext],
) -> dict[str, ReportSection]:
    """
    Narra las secciones en paralelo. El LLM parafrasea; el fallback entrega
    el contexto estructurado sin modificar. Nunca levanta por fallo de LLM.
    """
    async def _one(ctx: OrgSectionContext) -> tuple[str, ReportSection]:
        content_es, content_en = await generate_narrative(
            ctx.title_es,
            ctx.context_es,
            ctx.context_en,
            forbidden_words=ORG_FORBIDDEN_WORDS,
            emphasis_es=ORG_EMPHASIS_ES,
            emphasis_en=ORG_EMPHASIS_EN,
            # Cohorte: comparar casos entre sí es legítimo; lo prohibido
            # (comparar personas) no puede ocurrir — no hay datos individuales.
            check_comparisons=False,
        )
        return ctx.key, ReportSection(
            title_es=ctx.title_es,
            title_en=ctx.title_en,
            content_es=content_es,
            content_en=content_en,
        )

    results = await asyncio.gather(*[_one(ctx) for ctx in contexts])
    return dict(results)


# ─── Endpoint ────────────────────────────────────────────────────────────────

async def _build_org_report(
    assignment_id: str,
    company: Company,
    cases: dict[str, JanusCase],
    db: AsyncSession,
) -> OrgReportResponse:
    """
    Cuerpo compartido de /org-report (JSON) y /org-report.pdf.

    Requiere Clerk JWT con rol org:admin, scoped a la empresa del token.
    Aplica guardia de cohorte mínima. Nunca expone datos individuales.
    """
    # 1. Validar y cargar el assignment — scoped a la empresa del JWT
    try:
        aid = uuid.UUID(assignment_id)
    except ValueError:
        raise HTTPException(
            status_code=422, detail=f"assignment_id inválido: '{assignment_id}'"
        )

    assignment = await db.scalar(
        select(Assignment)
        .where(Assignment.id == aid)
        .where(Assignment.company_id == company.id)
    )
    if assignment is None:
        raise HTTPException(
            status_code=404, detail=f"Assignment '{assignment_id}' no encontrado."
        )

    # 2. Agregación compartida (aplica la guardia de cohorte internamente)
    m = await collect_assignment_metrics(db, aid, company.id)
    generated_at = datetime.now(timezone.utc).isoformat()

    # 3. Cohorte insuficiente → solo participación, sin métricas ni narrativa
    if not m.cohort_meets_minimum:
        return OrgReportResponse(
            assignment_id=assignment_id,
            assignment_name=assignment.name,
            generated_at=generated_at,
            cohort_meets_minimum=False,
            cohort_min_size=m.cohort_min_size,
            metrics=None,
            narrative={},
            narrative_backend="none",
            report_prompt_version=REPORT_PROMPT_VERSION,
            privacy_note=PRIVACY_NOTE_ES,
            privacy_note_en=PRIVACY_NOTE_EN,
        )

    # 3b. Intersección con otra cohorte de la empresa → mismo tratamiento que
    # cohorte chica (sin métricas ni narrativa), pero con motivo explícito:
    # el mínimo SÍ se cumple, lo que bloquea es la resta contra otro reporte.
    if m.privacy_hold:
        return OrgReportResponse(
            assignment_id=assignment_id,
            assignment_name=assignment.name,
            generated_at=generated_at,
            cohort_meets_minimum=True,
            cohort_min_size=m.cohort_min_size,
            privacy_hold=True,
            privacy_hold_reason=m.privacy_hold_reason,
            metrics=None,
            narrative={},
            narrative_backend="none",
            report_prompt_version=REPORT_PROMPT_VERSION,
            privacy_note=PRIVACY_NOTE_ES,
            privacy_note_en=PRIVACY_NOTE_EN,
        )

    # 4. Vectores de presión por caso (metadata del escenario)
    case_vectors: dict[str, list[str]] = {
        case_id: _case_pressure_vectors(cases.get(case_id))
        for case_id in assignment.case_ids
    }

    # 5. Contextos deterministas → narrativa LLM (degradación silenciosa)
    contexts = build_org_sections(m, case_vectors, assignment.name)
    narrative = await _narrate_sections(contexts)

    # 6. Bloque de métricas (Decimal → string, nunca float)
    metrics = OrgMetricsBlock(
        tokens_issued=m.tokens_issued,
        tokens_redeemed=m.tokens_redeemed,
        tokens_completed=m.tokens_completed,
        sessions_scored=m.sessions_scored,
        sessions_excluded_ambiguous=m.sessions_excluded_ambiguous,
        profile_distribution=m.profile_distribution,
        risk_tier_distribution=m.risk_tier_distribution,
        verification_depth_distribution=m.verification_depth_distribution,
        fall_rate=str(m.profile_rate("COMPROMETIDO")),
        verified_rate=str(m.profile_rate("VERIFICA")),
        over_reaction_rate=str(m.profile_rate("SOBRE_REACCION")),
        paralysis_rate=str(m.profile_rate("PARALISIS_OPERACIONAL")),
        silent_correct_rate=str(m.profile_rate("CORRECTO_SILENCIOSO")),
        unverified_action_rate=str(m.profile_rate("ACCION_NO_VERIFICADA")),
        avg_diucp=str(m.avg_diucp),
        avg_verification_depth=str(m.avg_verification_depth),
        avg_action_safety=str(m.avg_action_safety),
        avg_context_sensitivity=str(m.avg_context_sensitivity),
        avg_path_entropy=str(m.avg_path_entropy),
        avg_time_to_first_action_ms=str(m.avg_time_to_first_action_ms),
        avg_time_to_decision_ms=str(m.avg_time_to_decision_ms),
        silence_gap_count=m.silence_gap_count,
        silence_gap_rate=str(m.silence_gap_rate),
        case_metrics=[
            OrgCaseMetrics(
                case_id=c.case_id,
                sessions_count=c.sessions_count,
                profile_distribution=c.profile_distribution,
                avg_diucp=str(c.avg_diucp),
                fall_rate=str(c.fall_rate),
                over_reaction_rate=str(c.over_reaction_rate),
                silence_gap_count=c.silence_gap_count,
                silence_gap_rate=str(c.silence_gap_rate),
                pressure_vectors=case_vectors.get(c.case_id, []),
            )
            for c in m.case_metrics
        ],
    )

    # Telemetría de negocio sin PII (métrica agregada, jamás individual).
    track("org_report.generated", company_id=company.id, properties={
        "n_cases": len(m.case_metrics), "backend": settings.llm_backend.lower(),
    })

    return OrgReportResponse(
        assignment_id=assignment_id,
        assignment_name=assignment.name,
        generated_at=generated_at,
        cohort_meets_minimum=True,
        cohort_min_size=m.cohort_min_size,
        metrics=metrics,
        narrative=narrative,
        narrative_backend=settings.llm_backend.lower(),
        report_prompt_version=REPORT_PROMPT_VERSION,
        privacy_note=PRIVACY_NOTE_ES,
        privacy_note_en=PRIVACY_NOTE_EN,
    )


@router.get("/{assignment_id}/org-report", response_model=OrgReportResponse)
@limiter.limit("10/minute")
async def get_org_report(
    request: Request,
    assignment_id: str,
    company: Company = Depends(require_org_admin),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> OrgReportResponse:
    """Reporte organizacional narrado para un assignment (JSON)."""
    return await _build_org_report(assignment_id, company, cases, db)


@router.get("/{assignment_id}/org-report.pdf")
@limiter.limit("5/minute")
async def get_org_report_pdf(
    request: Request,
    assignment_id: str,
    lang: str = Query(default="es", pattern="^(es|en)$"),
    company: Company = Depends(require_org_admin),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """
    El mismo reporte organizacional, renderizado a PDF en el servidor
    (WeasyPrint) — deliverable idéntico para todos, con ?lang=es|en.

    501 si WeasyPrint no está instalado en la imagen (ver Dockerfile).
    """
    report = await _build_org_report(assignment_id, company, cases, db)
    # La nota de privacidad del PDF sigue el idioma pedido (el JSON queda en
    # ES por compatibilidad; las secciones narrativas ya son bilingües).
    report = report.model_copy(update={"privacy_note": PRIVACY_NOTE[lang]})
    try:
        pdf_bytes = render_org_report_pdf(report, lang=lang)
    except PdfRenderUnavailable as exc:
        raise HTTPException(status_code=501, detail=str(exc))

    filename = f"janus-org-report-{assignment_id}.pdf"
    track("org_report.pdf_downloaded", company_id=company.id, properties={
        "lang": lang,
    })
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
