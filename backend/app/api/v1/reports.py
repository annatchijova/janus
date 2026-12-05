"""
POST /api/v1/sessions/{id}/report

Separation contract:
  Layer 4 (scoring, deterministic) → stored in SimulationSession
  Layer 5 (explanation + narrative) → generated here, on demand

The scoring result is immutable. The report endpoint reads it and passes it
to the explanation engine (deterministic) and optionally to the LLM (generative).

LLM contract:
- The LLM receives a structured prompt built from the explanation layer output.
- The LLM cannot recalculate DIUCP, reinterpret events, or alter profiles.
- All LLM output is strictly narrative text within versioned sections.
- report_prompt_version pins the prompt so LLM output changes are auditable.

Current status: LLM narrative is STUBBED — deterministic explanation fills sections.
When backend/app/llm/ is implemented, replace _generate_narrative() with the
real LLM call. The contract (input/output shapes) must not change.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.case_adapter import JanusCase, load_cases_dir
from .session_case import resolve_session_case
from ...config import settings
from ...core.context_graph import parse_context_graph
from ...core.decision_trace import DecisionTrace, DerivedState
from ...core.explanation import explain
from ...core.risk_tier import tier_from_diucp
from ...core.scoring import DiucpResult, EventRecord
from ...core.schema_version import DIUCP_SPEC_VERSION
from ...core.state_machine import apply_transition, require_status
from .clerk_auth import require_org_admin
from ...db import get_db
from ...rate_limit import limiter
from ...models.company import Company
from ...llm import generate_narrative
from ...llm.dispatcher import REPORT_PROMPT_VERSION
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession, SessionEvent
from .schemas import DiucpSummary, ReportResponse, ReportSection, SystemNotes
from pathlib import Path

router = APIRouter(prefix="/sessions", tags=["sessions"])


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Narrative generation — dispatches to configured LLM backend
# ---------------------------------------------------------------------------

async def _generate_narrative(
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...] = (),
    emphasis_es: str = "",
    emphasis_en: str = "",
) -> tuple[str, str]:
    """
    Delegación async al dispatcher.
    generate_narrative es ahora async — await necesario.
    """
    return await generate_narrative(
        section_key, context_es, context_en,
        forbidden_words=forbidden_words,
        emphasis_es=emphasis_es,
        emphasis_en=emphasis_en,
    )


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/{session_id}/report", response_model=ReportResponse)
@limiter.limit("20/minute")
async def generate_session_report(
    request: Request,
    session_id: str,
    company: Company = Depends(require_org_admin),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> ReportResponse:
    """
    Generate the forensic report for a completed session.

    The report is generated on demand (not cached). The scoring result
    (DIUCP axes, behavioral profile) is read from the DB and cannot be
    changed by this endpoint. The LLM receives structured inputs only.
    """
    # 1. Parse session_id
    try:
        sid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid session_id: '{session_id}'")

    # 2. Load session from DB
    result = await db.execute(
        select(SimulationSession)
        .where(SimulationSession.id == sid)
        .where(SimulationSession.company_id == company.id)
    )
    session: SimulationSession | None = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

    # 2b. State machine guard — report requires SCORED or REPORTED
    require_status(
        session,
        {SessionStatus.SCORED, SessionStatus.REPORTED, SessionStatus.COMPLETED},
        operation="report generation",
    )

    # 3. Load case
    case = cases.get(session.case_id)
    if case is None:
        raise HTTPException(
            status_code=404,
            detail=f"Case '{session.case_id}' for session '{session_id}' not found.",
        )

    case = resolve_session_case(session, case)

    # 4. Reconstruct DiucpResult from stored session fields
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

    # 5. Load session events for explanation layer
    events_result = await db.execute(
        select(SessionEvent)
        .where(SessionEvent.session_id == sid)
        .order_by(SessionEvent.offset_ms)
    )
    db_events = events_result.scalars().all()
    events = [
        EventRecord(
            event_type=ev.event_type,
            offset_ms=ev.offset_ms,
            payload=ev.payload or {},
        )
        for ev in db_events
    ]

    # 6. Parse context graph
    context_graph = parse_context_graph(case.context_graph_raw)

    # 7. Reconstruct DecisionTrace from stored session data.
    # We construct directly (not via build()) to avoid re-scoring.
    # axis_values comes from the DB, not recomputed.
    # derived_states is empty (not stored, not needed for explanation).
    final_decision_str = (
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
        final_decision=final_decision_str,
        engine_version=session.engine_version or DIUCP_SPEC_VERSION,
    )

    # 8. Generate structured explanation (deterministic — no LLM)
    explanation = explain(trace, context_graph, case_data=None)

    # 9. Build report sections from explanation findings
    # Section mapping:
    #   1 → Summary (profile + DIUCP tier + organizational note)
    #   2 → Verification behavior (verification_depth finding)
    #   3 → Decision quality (action_safety + context_sensitivity findings)
    #   4 → Process gaps (silent_system_failure + process gaps)
    #   5 → Development direction (recommendations, no blame)

    _report_policy_fw = case.forbidden_words
    _report_policy_es = case.report_emphasis.es
    _report_policy_en = case.report_emphasis.en

    # Extract findings text from explanation
    findings_text: list[tuple[str, str, str, str]] = []  # (title_es, title_en, body_es, body_en)
    for f in explanation.findings:
        findings_text.append((
            f.axis,          # axis is a single string (not bilingual)
            f.axis,
            f.description_es,
            f.description_en,
        ))

    # Section 1: Summary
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

    # Sections 2–4: from explanation findings, mapped by DIUCP axis.
    # Each section corresponds to a specific set of axes.
    # This preserves the stable 5-section contract (section_1 through section_5).
    # Axis → section slot mapping. explanation.py produces findings for exactly
    # 3 axes: verification_depth, action_safety, context_sensitivity.
    # behavioral_consistency comes from history (no findings), and
    # silent_system_failure is handled in section_1 (summary).
    # Unmapped axes (future additions) go to slot 2 with a logged warning.
    _AXIS_TO_SLOT: dict[str, int] = {
        "verification_depth": 0,
        "action_safety": 1,
        "context_sensitivity": 1,
    }
    section_slots: list[list[tuple[str, str]]] = [[], [], []]
    for axis, _, body_es, body_en in findings_text:
        slot = _AXIS_TO_SLOT.get(axis)
        if slot is None:
            import logging
            logging.getLogger(__name__).warning(
                "report %s: finding axis %r not in _AXIS_TO_SLOT, "
                "defaulting to slot 2 (process gaps)", session_id, axis,
            )
            slot = 2
        section_slots[slot].append((body_es, body_en))

    section_titles = [
        ("Comportamiento de verificación", "Verification behavior"),
        ("Calidad de decisión", "Decision quality"),
        ("Gaps de proceso", "Process gaps"),
    ]
    # ── Secciones 2-4: generadas en paralelo ──────────────────────────────
    section_inputs: list[tuple[str, str, str, str]] = []
    for idx, (title_es, title_en) in enumerate(section_titles):
        slot_findings = section_slots[idx]
        if slot_findings:
            body_es = "\n\n".join(m[0] for m in slot_findings)
            body_en = "\n\n".join(m[1] for m in slot_findings)
        else:
            body_es = "Sin hallazgos adicionales en este eje."
            body_en = "No additional findings on this axis."
        section_inputs.append((title_es, title_en, body_es, body_en))

    async def _build_section(
        title_es: str, title_en: str, body_es: str, body_en: str
    ) -> ReportSection:
        content_es, content_en = await _generate_narrative(
            section_key=title_es,
            context_es=body_es,
            context_en=body_en,
            forbidden_words=_report_policy_fw,
            emphasis_es=_report_policy_es,
            emphasis_en=_report_policy_en,
        )
        return ReportSection(
            title_es=title_es,
            title_en=title_en,
            content_es=content_es,
            content_en=content_en,
        )

    import asyncio
    section_results: list[ReportSection] = list(
        await asyncio.gather(*[_build_section(*args) for args in section_inputs])
    )

    for idx, section in enumerate(section_results):
        sections[f"section_{idx + 2}"] = section

    # Section 5: Development direction (always section_5, stable key)
    process_gaps_es = "; ".join(
        g.available_action_es for g in explanation.process_gaps
    ) if explanation.process_gaps else "Ningún gap de proceso identificado."
    process_gaps_en = "; ".join(
        g.available_action_en for g in explanation.process_gaps
    ) if explanation.process_gaps else "No process gaps identified."

    sections["section_5"] = ReportSection(
        title_es="Dirección de desarrollo",
        title_en="Development direction",
        content_es=process_gaps_es,
        content_en=process_gaps_en,
    )

    # 10. Build response
    diucp_summary = DiucpSummary(
        verification_depth=diucp_result.verification_depth,
        action_safety=diucp_result.action_safety,
        context_sensitivity=str(diucp_result.context_sensitivity),
        diucp=str(diucp_result.diucp),
        risk_tier=risk_tier.value,
    )

    system_notes = SystemNotes(
        silent_system_failure=diucp_result.silent_system_failure,
        behavioral_profile=profile_name,
        confidence="high" if len(events) >= 3 else "low",
        engine_version=session.engine_version or DIUCP_SPEC_VERSION,
        report_prompt_version=REPORT_PROMPT_VERSION,
    )

    # 10b. State machine: SCORED → REPORTED (idempotent — already REPORTED = no-op)
    if session.status == SessionStatus.SCORED:
        apply_transition(session, SessionStatus.REPORTED)
        session.report_generated_at = datetime.now(timezone.utc)
        await db.commit()

    return ReportResponse(
        session_id=session_id,
        report=sections,
        behavioral_profile=profile_name,
        diucp_summary=diucp_summary,
        system_notes=system_notes,
    )
