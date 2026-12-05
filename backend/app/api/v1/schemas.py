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
    trigger: str          # button code that routes to this branch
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

    Determinism contract: same (case_id, decision_path, events) always produce
    the same trace_hash and DIUCP score. The session_id changes per request but
    the trace_hash over inputs does not.

    SEGURIDAD (Hallazgo 2): este endpoint NO tiene autenticación (demo público).
    El user_id se acepta por compatibilidad de schema pero NO se usa para
    enlazar la sesión ni para leer historial — hacerlo permitiría a un caller no
    autenticado filtrar/envenenar los datos de un usuario registrado. Toda
    sesión creada acá es anónima (user_id/company_id NULL). El historial de
    usuario autenticado, si se requiere, debe ir por un endpoint con auth Clerk.

    decision_path: NOT authoritative. The branch is resolved on the server from
    the ordered events (core.branch_resolution); this field is kept only to
    record a client/server disagreement, which is how a frontend regression
    becomes visible. Optional, and ignored for scoring.
    """
    case_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9._-]+$')
    # Aceptado por compatibilidad; IGNORADO para linkage/historial (ver docstring).
    user_id: str = Field(pattern=r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
    decision_path: str | None = Field(default=None, max_length=8)
    events: list[RawEventIn] = Field(default_factory=list)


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


class ConfigVerification(BaseModel):
    """
    Config parameter verification during replay.

    Compares the config_hash stored at session creation time against the
    config_hash that would be produced by the current engine settings.

    matches=True: same weights, thresholds, and noise params were in effect.
    matches=False: parameters changed since the original session. The score
        from replay may differ from the original even with the same events,
        because the weight_set was different.
    stored_config_hash=None: session was created before Fase 4-A.2 (pre-migration).
        Verification cannot be performed. This is a known limitation, not an error.
    """
    stored_config_hash: str | None   # config_hash from original session (None = legacy)
    current_config_hash: str         # config_hash of the currently running engine
    matches: bool | None             # None when stored_config_hash is None (unverifiable)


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
    config_verification: compares stored config_hash vs current engine config_hash.
        A mismatch means parameters changed — the score may legitimately differ
        from the original. See ConfigVerification docstring.
    """
    session_id: str
    original_trace_hash: str
    hash_verification: HashVerification
    config_verification: ConfigVerification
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


# ---------------------------------------------------------------------------
# GET /api/v1/users/{user_id}/profile
# ---------------------------------------------------------------------------

class DiucpTrendEntry(BaseModel):
    """One data point in the user's DIUCP history."""
    session_id: str
    case_id: str
    diucp: str          # Decimal as string
    risk_tier: str      # RiskTier value
    started_at: str     # ISO 8601


class UserProfileResponse(BaseModel):
    """
    Output of GET /api/v1/users/{user_id}/profile.

    Individual-level behavioral analytics — the per-user counterpart to
    GET /companies/{id}/insights.

    behavioral_consistency: current value derived from the last
    N_SESSIONS_WINDOW scored sessions. None if fewer than 2 sessions.
    This is the same value that is stored in session.behavioral_consistency
    when a NEW session is scored — i.e., consistency as it stands NOW,
    not as it was at the time of any specific session.

    diucp_trend: ordered chronologically (oldest → newest), capped at
    N_SESSIONS_WINDOW entries. Use for sparkline / progress charts.

    All Decimal values serialized as strings. No floats.
    """
    user_id: str
    total_sessions: int                       # total scored sessions ever
    avg_diucp: str                            # Decimal string, or "N/A" if 0 sessions
    behavioral_consistency: str | None        # Decimal string, or None (< 2 sessions)
    risk_tier_distribution: dict[str, int]    # tier_value → count
    behavioral_profile_distribution: dict[str, int]  # profile_value → count
    diucp_trend: list[DiucpTrendEntry]        # chronological, last N sessions
    silent_system_failure_rate: str           # Decimal string


# ---------------------------------------------------------------------------
# GET /api/v1/config
# ---------------------------------------------------------------------------

class ConfigResponse(BaseModel):
    """
    Output of GET /api/v1/config.

    The active engine configuration — scoring parameters currently in effect.
    config_hash is the SHA-256 fingerprint of all parameters below.
    It must equal the config_hash stored in sessions scored with this engine.

    All Decimal values serialized as strings. No floats.
    """
    engine_version: str             # DIUCP_SPEC_VERSION (e.g. "1.0.0")
    config_version: str             # DiucpConfigV1 schema version (e.g. "1.0.0")
    config_hash: str                # SHA-256 of canonical parameter JSON (64 hex chars)
    weights: dict[str, Any]           # w_verification, w_action_safety, w_context, w_consistency, calibration_id
    risk_tier_thresholds: dict[str, Any]  # resilient, observant, uncertain (Decimal strings)
    noise_model: dict[str, Any]       # min_events_high_confidence, invalid_rate_high_threshold
    consistency_model: dict[str, Any] # reference_std (Decimal string)


# ---------------------------------------------------------------------------
# GET /api/v1/sessions/{id}/bundle
# ---------------------------------------------------------------------------

class BundleEventRecord(BaseModel):
    """One canonical event in the sealed bundle."""
    event_type: str
    offset_ms: int
    payload: dict[str, Any]


class BundleSessionInfo(BaseModel):
    """
    Session identity and audit chain fields included in the bundle.

    This is the chain-of-custody anchor — every field here is reproduced
    verbatim from the session record and covered by bundle_hash.
    """
    session_id: str
    case_id: str
    case_hash: str          # SHA-256 of case JSON at scoring time
    status: str
    decision_path: str
    started_at: str         # ISO 8601
    completed_at: str | None
    engine_version: str | None
    trace_hash: str | None  # SHA-256 of events + case + engine (from DecisionTrace)
    config_hash: str | None # SHA-256 of DiucpConfigV1 params at scoring time


class BundleResponse(BaseModel):
    """
    Output of GET /api/v1/sessions/{id}/bundle.

    A sealed, self-contained reproducibility package for one session.
    Designed to be exported to disk and verified offline — no live system
    access required after export.

    bundle_hash: SHA-256 of the canonical bundle content (session identity,
        events, scoring output). Covers everything an auditor needs to verify
        the score is deterministic. Does NOT cover the explanation (derived)
        or bundle metadata (bundle_id, bundle_created_at).

    Verification protocol:
      1. Check bundle_hash against the content fields.
      2. Check session.trace_hash matches DecisionTrace.build() with the stored events.
      3. Check session.config_hash matches the engine's current DiucpConfigV1.
      4. Check scoring.axis_values.diucp matches the formula.

    scoring: full DecisionTrace.to_audit_dict() — includes axis_values, telemetry,
        derived_states, and the trace_hash.
    explanation: ExplanationTrace.to_dict() — deterministic breakdown of how each
        event contributed to each axis. No LLM.
    config_audit: DiucpConfigV1.to_audit_dict() for the currently running engine.
        Compare config_audit.config_hash against session.config_hash to verify
        parameter stability.
    """
    bundle_id: str          # UUID of this export (new per request — not part of hash)
    bundle_version: str     # Bundle schema version: "1.0.0"
    bundle_created_at: str  # ISO 8601 of when this bundle was generated

    bundle_hash: str        # SHA-256 of canonical content (see docstring)

    session: BundleSessionInfo
    events: list[BundleEventRecord]
    scoring: dict[str, Any]       # DecisionTrace.to_audit_dict()
    explanation: dict[str, Any]   # ExplanationTrace.to_dict()
    config_audit: dict[str, Any]  # DiucpConfigV1.to_audit_dict() (current engine)
