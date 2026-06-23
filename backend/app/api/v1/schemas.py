"""
Janus API — Pydantic request/response schemas for v1 endpoints.

Invariants:
- No floats anywhere. Decimal fields serialized as strings.
- All numeric scores: str (Decimal) or int. Never float.
- Bilingual fields: _es / _en suffix or nested {es, en} objects.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Shared
# ---------------------------------------------------------------------------

class LocalizedStr(BaseModel):
    es: str
    en: str


# ---------------------------------------------------------------------------
# GET /api/v1/cases/{case_id}
# ---------------------------------------------------------------------------

class CaseValidation(BaseModel):
    """Result of case integrity checks performed at request time."""
    sha256_valid: bool
    context_graph_valid: bool
    decision_tree_complete: bool   # all branches have behavioral_profile
    engine_compatible: bool        # case version is supported by this engine


class CaseSimulation(BaseModel):
    """Simulation surface — what the participant sees."""
    channel: str
    timing_context: dict[str, Any]
    sender: dict[str, Any]
    email: dict[str, Any]


class CaseBranch(BaseModel):
    """One branch in the decision tree — scored outcomes."""
    behavioral_profile: str
    action_safety: int
    gap: str | None


class CaseResponse(BaseModel):
    """
    Frozen simulation contract for one case.

    contract rule: this response is the execution boundary.
    If sha256_valid or context_graph_valid is False, the case cannot be executed.
    The engine MUST refuse to create sessions for invalid cases.

    context_graph_hash: SHA-256 of context_graph_raw (sort_keys=True JSON encoding).
    Used to pin exact context_graph version in DecisionTrace audit trail.
    engine_version: DIUCP spec version this response was built with.
    """
    case_id: str
    schema_version: str           # case JSON version (e.g. "1.0.0")
    engine_compatibility: str     # minimum engine version (e.g. ">=1.0.0")
    engine_version: str           # DIUCP spec version (e.g. "1.0.0")
    sha256: str
    context_graph_hash: str       # SHA-256 of context_graph_raw — pins context graph version

    category: str                 # MALICIOSO | BENIGNO | AMBIGUO
    difficulty: str               # BAJO | MEDIO | ALTO

    context_graph: dict[str, Any]
    simulation: CaseSimulation
    decision_tree: dict[str, CaseBranch]
    button_set: dict[str, Any]

    validation: CaseValidation


# ---------------------------------------------------------------------------
# POST /api/v1/sessions
# ---------------------------------------------------------------------------

class RawEventIn(BaseModel):
    """
    One raw UI event from the frontend.

    raw_type must be a valid RawEventType string (or canonical EventType string
    for backwards compatibility). The normalizer resolves it.
    """
    raw_type: str
    offset_ms: int = Field(ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("raw_type")
    @classmethod
    def raw_type_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("raw_type cannot be empty")
        return v.strip()


class SessionCreateRequest(BaseModel):
    """
    Input to POST /api/v1/sessions.

    Determinism contract: same (case_id, decision_path, events, prior_consistency)
    always produces the same trace_hash. The session_id changes per request but
    the scoring output does not.

    decision_path: the branch key the participant submitted (e.g. "A", "B", "NONE").
    Validated against the case's decision_tree at request time.
    """
    case_id: str
    user_id: str
    decision_path: str
    events: list[RawEventIn] = Field(default_factory=list)
    prior_consistency: str | None = None   # Decimal as string; None = first session


class DiucpAxes(BaseModel):
    """DIUCP axis values — all numerics as strings (Decimal-safe)."""
    verification_depth: int
    action_safety: int
    context_sensitivity: str       # Decimal as string
    behavioral_consistency: str | None
    silent_system_failure: bool
    diucp: str                     # composite Decimal as string


class SessionCreateResponse(BaseModel):
    """
    Output of POST /api/v1/sessions.

    trace_hash is deterministic: same input → same hash.
    Use it for replay verification.

    invalid_event_count: number of events dropped because their raw_type was
    unrecognized. 0 in soft mode (events silently dropped). In strict mode this
    never appears in a 200 response because unknown types trigger a 422.
    """
    session_id: str
    case_id: str
    diucp: DiucpAxes
    behavioral_profile: str
    risk_tier: str                 # RESILIENT | OBSERVANT | UNCERTAIN | REQUIRES_TRAINING
    trace_hash: str
    engine_version: str
    invalid_event_count: int = 0   # events dropped due to unknown raw_type


# ---------------------------------------------------------------------------
# GET /api/v1/sessions/{id}/report
# ---------------------------------------------------------------------------

class ReportSection(BaseModel):
    """One bilingual section of the forensic report."""
    title_es: str
    title_en: str
    content_es: str
    content_en: str


class DiucpSummary(BaseModel):
    """DIUCP summary for report header — key axes only."""
    verification_depth: int
    action_safety: int
    context_sensitivity: str      # Decimal as string
    diucp: str                    # composite Decimal as string
    risk_tier: str


class SystemNotes(BaseModel):
    """Engine-level metadata for the report."""
    silent_system_failure: bool
    behavioral_profile: str
    confidence: str               # "high" | "medium" | "low"
    engine_version: str
    report_prompt_version: str


class ReportResponse(BaseModel):
    """
    Output of GET /api/v1/sessions/{id}/report.

    Separation contract:
    - diucp_summary: comes from the stored DiucpResult (immutable, deterministic)
    - report.sections: generated by the explanation layer (deterministic) +
      LLM narrative (generative, version-pinned by report_prompt_version)
    - The LLM cannot alter diucp_summary or system_notes.
    """
    session_id: str

    report: dict[str, ReportSection]   # "section_1" .. "section_5"

    behavioral_profile: str
    diucp_summary: DiucpSummary
    system_notes: SystemNotes
