"""
GET /api/v1/sim/report/{session_id}

Reporte forense del participante — autenticado por cookie (token), no admin key.

Valida que la sesión pertenezca al token activo antes de generar el reporte.
Usa exactamente el mismo pipeline que reports.py (explicación determinista + LLM).

PRIVACIDAD: el participante solo puede ver sus propias sesiones.
El token nunca se expone — solo valida ownership via cookie.

Ruta: app/api/v1/sim_report.py
Registrar en main.py ANTES del router de sim_sessions:
  from .api.v1 import sim_report
  app.include_router(sim_report.router, prefix="/api/v1")
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from .session_case import resolve_session_case
from ...core.context_graph import parse_context_graph
from ...core.decision_trace import DecisionTrace
from ...core.explanation import explain
from ...core.risk_tier import tier_from_diucp
from ...core.scoring import DiucpResult, EventRecord
from ...core.schema_version import DIUCP_SPEC_VERSION
from ...core.state_machine import apply_transition, require_status
from ...db import get_db
from ...llm import generate_narrative
from ...rate_limit import limiter
from ...llm.dispatcher import REPORT_PROMPT_VERSION
from ...models.session import (
    BehavioralProfile, SessionStatus, SimulationSession, SessionEvent,
)
from .schemas import DiucpSummary, ReportResponse, ReportSection, SystemNotes
from .sim_auth import get_sim_token
from ...models.simulation_token import SimulationToken

router = APIRouter(prefix="/sim", tags=["simulation"])


def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


@router.get("/sessions/{session_id}/report", response_model=ReportResponse)
@limiter.limit("20/minute")
async def get_participant_report(
    request: Request,
    session_id: str,
    token: SimulationToken = Depends(get_sim_token),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> ReportResponse:
    """
    Reporte forense para el participante autenticado por cookie.

    Solo retorna el reporte si la sesión pertenece al token activo.
    403 para cualquier sesión que no sea del token — sin info leak.
    """
    try:
        sid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"session_id inválido: '{session_id}'")

    # Cargar sesión
    session = await db.scalar(
        select(SimulationSession).where(SimulationSession.id == sid)
    )
    if session is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Validar ownership — la sesión debe pertenecer a este token
    if session.token_id != token.token:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Estado válido para reporte
    require_status(
        session,
        {SessionStatus.SCORED, SessionStatus.REPORTED, SessionStatus.COMPLETED},
        operation="participant report",
    )

    # Cargar caso
    case = cases.get(session.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    case = resolve_session_case(session, case)

    # Reconstruir DiucpResult desde campos del DB
    diucp_result = DiucpResult(
        verification_depth=session.verification_depth or 0,
        action_safety=session.action_safety or 0,
        context_sensitivity=Decimal(str(session.context_sensitivity or "0")),
        behavioral_consistency=(
            Decimal(str(session.behavioral_consistency))
            if session.behavioral_consistency is not None else None
        ),
        silent_system_failure=bool(session.silent_system_failure),
        diucp=Decimal(str(session.diucp or "0")),
        behavioral_profile=session.behavioral_profile or BehavioralProfile.COMPROMETIDO,
        path_entropy=Decimal(str(session.path_entropy or "0")),
        hesitation_count=session.hesitation_count or 0,
        channel_switch_count=session.channel_switch_count or 0,
        context_retrievals=session.context_retrievals or 0,
        decoy_interaction=bool(session.decoy_interaction),
        time_to_first_action_ms=session.time_to_first_action_ms,
        time_to_decision_ms=session.time_to_decision_ms,
    )

    # Cargar eventos
    db_events = (await db.execute(
        select(SessionEvent)
        .where(SessionEvent.session_id == sid)
        .order_by(SessionEvent.offset_ms)
    )).scalars().all()

    events = [
        EventRecord(
            event_type=ev.event_type,
            offset_ms=ev.offset_ms,
            payload=ev.payload or {},
        )
        for ev in db_events
    ]

    # Contexto y trace
    context_graph = parse_context_graph(case.context_graph_raw)
    final_decision = (
        session.decision_path.value
        if hasattr(session.decision_path, "value")
        else str(session.decision_path or "NONE")
    )
    trace = DecisionTrace(
        session_id=sid,
        case_id=session.case_id,
        case_hash=session.case_hash or "",
        context_graph_version=context_graph.version,
        events=tuple(events),
        derived_states=(),
        axis_values=diucp_result,
        final_decision=final_decision,
        engine_version=session.engine_version or DIUCP_SPEC_VERSION,
    )

    # Explicación determinista
    explanation = explain(trace, context_graph, case_data=None)

    # Construir secciones (misma lógica que reports.py)
    _fw = case.forbidden_words
    _emph_es = case.report_emphasis.es
    _emph_en = case.report_emphasis.en

    async def _narrate(key: str, body_es: str, body_en: str) -> tuple[str, str]:
        return await generate_narrative(
            key, body_es, body_en,
            forbidden_words=_fw,
            emphasis_es=_emph_es,
            emphasis_en=_emph_en,
        )

    # Sección 1: resumen (determinista, sin LLM)
    risk_tier = tier_from_diucp(diucp_result.diucp)
    profile_name = diucp_result.behavioral_profile.value
    summary_es = (
        f"Perfil detectado: {profile_name}. "
        f"Tier de riesgo: {risk_tier.value}. "
        f"DIUCP compuesto: {diucp_result.diucp}."
    )
    summary_en = (
        f"Detected profile: {profile_name}. "
        f"Risk tier: {risk_tier.value}. "
        f"Composite DIUCP: {diucp_result.diucp}."
    )
    if explanation.silent_failure_note_es:
        summary_es += " " + explanation.silent_failure_note_es
    if explanation.silent_failure_note_en:
        summary_en += " " + explanation.silent_failure_note_en

    sections: dict[str, ReportSection] = {
        "section_1": ReportSection(
            title_es="Resumen ejecutivo",
            title_en="Executive summary",
            content_es=summary_es,
            content_en=summary_en,
        ),
    }

    # Secciones 2-4: paralelas con asyncio.gather
    import asyncio

    _AXIS_TO_SLOT: dict[str, int] = {
        "verification_depth": 0,
        "action_safety": 1,
        "context_sensitivity": 1,
    }
    section_slots: list[list[tuple[str, str]]] = [[], [], []]
    for f in explanation.findings:
        slot = _AXIS_TO_SLOT.get(f.axis, 2)
        section_slots[slot].append((f.description_es, f.description_en))

    section_titles = [
        ("Comportamiento de verificación", "Verification behavior"),
        ("Calidad de decisión", "Decision quality"),
        ("Gaps de proceso", "Process gaps"),
    ]

    section_inputs: list[tuple[str, str, str, str]] = []
    for idx, (title_es, title_en) in enumerate(section_titles):
        findings = section_slots[idx]
        if findings:
            body_es = "\n\n".join(m[0] for m in findings)
            body_en = "\n\n".join(m[1] for m in findings)
        else:
            body_es = "Sin hallazgos adicionales en este eje."
            body_en = "No additional findings on this axis."
        section_inputs.append((title_es, title_en, body_es, body_en))

    async def _build(title_es: str, title_en: str, body_es: str, body_en: str) -> ReportSection:
        content_es, content_en = await _narrate(title_es, body_es, body_en)
        return ReportSection(
            title_es=title_es, title_en=title_en,
            content_es=content_es, content_en=content_en,
        )

    section_results: list[ReportSection] = list(
        await asyncio.gather(*[_build(*args) for args in section_inputs])
    )
    for idx, sec in enumerate(section_results):
        sections[f"section_{idx + 2}"] = sec

    # Sección 5: dirección de desarrollo (determinista)
    gaps_es = "; ".join(
        g.available_action_es for g in explanation.process_gaps
    ) if explanation.process_gaps else "Ningún gap de proceso identificado."
    gaps_en = "; ".join(
        g.available_action_en for g in explanation.process_gaps
    ) if explanation.process_gaps else "No process gaps identified."

    sections["section_5"] = ReportSection(
        title_es="Dirección de desarrollo",
        title_en="Development direction",
        content_es=gaps_es,
        content_en=gaps_en,
    )

    # Transición de estado
    if session.status == SessionStatus.SCORED:
        apply_transition(session, SessionStatus.REPORTED)
        session.report_generated_at = datetime.now(timezone.utc)
        await db.commit()

    return ReportResponse(
        session_id=session_id,
        report=sections,
        behavioral_profile=profile_name,
        diucp_summary=DiucpSummary(
            verification_depth=diucp_result.verification_depth,
            action_safety=diucp_result.action_safety,
            context_sensitivity=str(diucp_result.context_sensitivity),
            diucp=str(diucp_result.diucp),
            risk_tier=risk_tier.value,
        ),
        system_notes=SystemNotes(
            silent_system_failure=diucp_result.silent_system_failure,
            behavioral_profile=profile_name,
            confidence="high" if len(events) >= 3 else "low",
            engine_version=session.engine_version or DIUCP_SPEC_VERSION,
            report_prompt_version=REPORT_PROMPT_VERSION,
        ),
    )
