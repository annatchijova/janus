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


class NoiseMetrics(BaseModel):
    """
    Event stream quality assessment for one session.

    Fields mirror SessionNoiseMetrics from core/noise_model.py.
    All Decimal values serialized as strings.
    validity_flags: contains exactly ["VALID"] if no quality issues found.
    """
    total_events_received: int
    canonical_event_count: int
    invalid_event_count: int
    invalid_event_rate: str           # Decimal as string
    session_truncated: bool
    ui_dropoff_risk: str              # "HIGH" | "MEDIUM" | "LOW"
    missing_event_probability: str   # Decimal as string
    validity_flags: list[str]        # "VALID" | "TRUNCATED" | "HIGH_INVALID_RATE" | "SPARSE" | "EMPTY"


class SessionCreateResponse(BaseModel):
    """
    Output of POST /api/v1/sessions.

    trace_hash is deterministic: same input → same hash.
    Use it for replay verification.

    invalid_event_count: number of events dropped because their raw_type was
    unrecognized. 0 in soft mode (events silently dropped). In strict mode this
    never appears in a 200 response because unknown types trigger a 422.

    noise_metrics: stream quality assessment. Qualifies DIUCP confidence.
    """
    session_id: str
    case_id: str
    diucp: DiucpAxes
    behavioral_profile: str
    risk_tier: str                 # RESILIENT | OBSERVANT | UNCERTAIN | REQUIRES_TRAINING
    trace_hash: str
    engine_version: str
    invalid_event_count: int = 0   # events dropped due to unknown raw_type
    noise_metrics: NoiseMetrics


# ---------------------------------------------------------------------------
# GET /api/v1/sessions/{id}
# ---------------------------------------------------------------------------

class SessionResponse(BaseModel):
    """
    Output of GET /api/v1/sessions/{id}.

    Returns the stored session record with full DIUCP axes and audit metadata.
    This is the ground-truth read of what was persisted after POST /sessions.

    Design contract (3-layer separation):
    - diucp: comes from the stored DiucpResult (immutable after SCORED)
    - trace_hash: deterministic fingerprint of the scoring inputs
    - event_count: number of canonical events stored in session_events
    The narrative layer (reports) is NOT included here — use GET /{id}/report.
    """
    session_id: str
    case_id: str
    case_hash: str
    status: str                     # SessionStatus value
    decision_path: str
    behavioral_profile: str | None
    risk_tier: str                  # derived from stored diucp
    diucp: DiucpAxes | None        # None if session is not yet SCORED
    trace_hash: str | None
    engine_version: str | None
    trace_version: int
    event_count: int                # canonical events in session_events table
    started_at: str                 # ISO 8601
    completed_at: str | None        # ISO 8601 or None


# ---------------------------------------------------------------------------
# GET /api/v1/sessions
# ---------------------------------------------------------------------------

class SessionListItem(BaseModel):
    """Summary row for GET /api/v1/sessions list."""
    session_id: str
    case_id: str
    status: str
    behavioral_profile: str | None
    risk_tier: str
    diucp: str | None              # composite Decimal as string, or None
    trace_hash: str | None
    started_at: str                # ISO 8601
    completed_at: str | None


class SessionListResponse(BaseModel):
    """Paginated list of sessions with optional filters."""
    items: list[SessionListItem]
    total: int
    page: int
    page_size: int
    has_next: bool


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


# ---------------------------------------------------------------------------
# POST /api/v1/sessions/{id}/replay
# ---------------------------------------------------------------------------

class HashVerification(BaseModel):
    """Result of determinism verification during replay."""
    expected_hash: str    # stored trace_hash from original session
    computed_hash: str    # hash computed by replay engine
    matches: bool         # True = determinism confirmed


class ReplayResponse(BaseModel):
    """
    Output of POST /api/v1/sessions/{id}/replay.

    Reconstructs the full scoring pipeline from stored canonical events and
    verifies the trace_hash matches. This is the external determinism proof:
    same inputs → same outputs, always.

    is_deterministic: True when computed_hash == expected_hash.
    trace: to_audit_dict() output (full DecisionTrace serialization).
    explanation_trace: structured ExplanationTrace (axis breakdown, event attribution,
                       counterfactuals). No LLM. Deterministic.
    """
    session_id: str
    original_trace_hash: str
    hash_verification: HashVerification
    is_deterministic: bool
    replay_engine_version: str
    trace: dict[str, Any]            # DecisionTrace.to_audit_dict()
    explanation_trace: dict[str, Any]  # ExplanationTrace.to_dict()


# ---------------------------------------------------------------------------
# GET /api/v1/companies/{company_id}/insights
# ---------------------------------------------------------------------------

class OrgInsightsResponse(BaseModel):
    """
    Aggregated behavioral intelligence for one company's session cohort.

    Requires at least cohort_min_size sessions (from config) to be considered valid.
    If cohort_valid=False, fields are still populated but confidence is LOW.

    All Decimal fields serialized as strings.
    Histograms are fixed-length lists indexed by level (0-4 for verification_depth
    and action_safety).

    primary_gap_es / primary_gap_en: most common process gap description
    (bilingual text, controlled vocabulary — not LLM-generated).
    """
    company_id: str
    session_count: int
    cohort_valid: bool           # session_count >= settings.cohort_min_size
    avg_diucp: str               # Decimal as string (or "N/A" if 0 sessions)
    distribution_risk_tier: dict[str, int]   # tier_value → count
    behavioral_profile_matrix: dict[str, int]  # profile_value → count
    silent_system_failure_rate: str           # Decimal as string
    verification_depth_histogram: list[int]  # [count_at_0, count_at_1, ..., count_at_4]
    action_safety_risk_curve: list[int]      # [count_at_0, ..., count_at_4]
    primary_gap_es: str   # most common process gap (Spanish)
    primary_gap_en: str   # most common process gap (English)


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
