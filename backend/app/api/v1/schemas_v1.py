"""
Janus Public API — Session schema v1 (FROZEN).

THIS FILE IS A CONTRACT. The rules are:

  PATCH (1.0.x): backward-compatible validation fixes. Zero field changes.
  MINOR (1.x.0): additive optional fields only. Never remove, never rename.
  MAJOR (x.0.0): any field removal, rename, or semantic change.
                 Requires a new route (/api/v2/sessions/{id}) and a
                 migration function. The v1 route must continue to work.

DO NOT ADD required fields to existing v1 models.
DO NOT RENAME fields in existing v1 models.
DO NOT CHANGE field types in existing v1 models.
DO NOT REMOVE fields from existing v1 models.

When in doubt: add optional fields (Field(default=None)).

Separation from internal schemas (schemas.py):
  v1 (this file): customer-facing, stable, versioned.
                  Separates "what we guarantee" from "how we compute it".
  internal:       debug/audit fields (trace_hash, trace_version, etc.)
                  Can change freely as the engine evolves.

Structure of PublicSessionV1:
  session_metadata  — identity and lifecycle (who, when, what state)
  diucp_result      — scored output with spec version (immutable after SCORED)
  event_summary     — aggregated event signal (NOT raw events — no flood)
  context_snapshot  — cryptographic pinning of the scoring context
  report_status     — has a report been generated?
  audit             — minimal audit chain (trace_hash, engine_version)

PublicSessionListV1 wraps list results with pagination metadata.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ...core.schema_version import SESSION_PUBLIC_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Nested models — all frozen (no post_init mutations)
# ---------------------------------------------------------------------------

class SessionMetadataV1(BaseModel):
    """Session identity and lifecycle state.

    Fields guaranteed stable:
      session_id, case_id, status, decision_path, started_at, completed_at
    """
    session_id: str
    case_id: str
    status: str                 # SessionStatus value string
    decision_path: str          # DecisionPath value string
    started_at: str             # ISO 8601 UTC
    completed_at: str | None    # ISO 8601 UTC or None if not yet closed


class DiucpResultV1(BaseModel):
    """Scored DIUCP output — immutable after session reaches SCORED status.

    spec_version pins which DIUCP specification produced this result.
    If spec_version changes, the semantics of the axis values may differ
    even if the numeric values appear identical.

    All numeric fields are strings (Decimal-safe, no-float invariant).
    """
    spec_version: str           # e.g. "1.0.0" — DIUCP spec that scored this
    verification_depth: int     # 0–4 ordinal
    action_safety: int          # 0–4 ordinal
    context_sensitivity: str    # Decimal as string
    behavioral_consistency: str | None  # Decimal as string; None = first session
    silent_system_failure: bool
    diucp: str                  # composite Decimal as string
    behavioral_profile: str     # BehavioralProfile value
    risk_tier: str              # RiskTier value (external communication layer)


class EventSummaryV1(BaseModel):
    """Aggregated event stream statistics.

    Returns counts, not raw events. Customers need signals, not floods.

    total_canonical: canonical events stored in session_events (SCROLL excluded).
    has_decision_submit: True if participant explicitly submitted a decision.
    verification_events: count of events that contributed to the verification axis
        (HOVER_*, INSPECT_HEADERS, CONTEXT_RETRIEVAL, OPEN_TICKET, CHANNEL_SWITCH,
        VERIFY_EXTERNAL). Indicates active investigation behavior.
    implicit_events: count of implicit behavioral signals (HOVER_*, CLICK_LINK,
        CHANNEL_SWITCH, ABANDON_SESSION, SILENT_CLOSE, DECOY_INTERACTION).
        These are the most forensically valuable — unconstrained, not declared.
    """
    total_canonical: int
    has_decision_submit: bool
    verification_events: int    # events contributing to verification axis
    implicit_events: int        # unconstrained behavioral signals


class ContextSnapshotV1(BaseModel):
    """Cryptographic pinning of the scoring context.

    case_hash: SHA-256 of the full case JSON at scoring time.
        Guarantees this session was scored against exactly this case version.
        If the case is mutated post-hoc, case_hash will not match.

    For full context reproducibility, use POST /sessions/{id}/replay.
    """
    case_hash: str              # SHA-256 of case JSON


class ReportStatusV1(BaseModel):
    """Report generation state for this session.

    is_reported: True if GET /sessions/{id}/report has been called
        (session status transitioned SCORED → REPORTED).
    report_generated_at: timestamp of the first report generation, or None.
    """
    is_reported: bool
    report_generated_at: str | None     # ISO 8601 or None


class SessionAuditV1(BaseModel):
    """Minimal audit chain fields included in the public contract.

    trace_hash: SHA-256 fingerprint of the scoring inputs. Deterministic:
        same inputs + same engine = same hash. Use POST /replay to verify.
    engine_version: DIUCP engine version that produced the trace_hash.
        Must match diucp_result.spec_version for fully reproducible sessions.
    """
    trace_hash: str | None
    engine_version: str | None


# ---------------------------------------------------------------------------
# Top-level public session contract
# ---------------------------------------------------------------------------

class PublicSessionV1(BaseModel):
    """
    GET /api/v1/sessions/{id} — public session resource (schema v1).

    This is the stable customer-facing contract.
    See module docstring for the field freezing policy.

    schema_version: always "1.0.0" for this schema. Consumers MUST check this
        field before parsing. A different value indicates a migration is needed.
    """
    schema_version: str = Field(
        default=SESSION_PUBLIC_SCHEMA_VERSION,
        description="Public session schema version. Frozen: 1.0.0.",
    )
    session_metadata: SessionMetadataV1
    diucp_result: DiucpResultV1 | None  # None until session reaches SCORED
    event_summary: EventSummaryV1
    context_snapshot: ContextSnapshotV1
    report_status: ReportStatusV1
    audit: SessionAuditV1


# ---------------------------------------------------------------------------
# List variant
# ---------------------------------------------------------------------------

class SessionListItemV1(BaseModel):
    """
    One row in GET /api/v1/sessions — public list item (schema v1).

    Lighter than PublicSessionV1 — no event_summary or context_snapshot.
    Designed for dashboard rendering: status, score, tier per session.
    """
    session_id: str
    case_id: str
    status: str
    behavioral_profile: str | None
    risk_tier: str
    diucp: str | None           # composite Decimal as string, or None if not scored
    started_at: str             # ISO 8601
    completed_at: str | None    # ISO 8601 or None


class SessionListV1Response(BaseModel):
    """
    GET /api/v1/sessions — paginated list (schema v1).

    schema_version mirrors PublicSessionV1 for consumer consistency.
    """
    schema_version: str = Field(default=SESSION_PUBLIC_SCHEMA_VERSION)
    items: list[SessionListItemV1]
    total: int
    page: int
    page_size: int
    has_next: bool
