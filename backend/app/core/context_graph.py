"""
Context Graph — versioned schema for case scenario context.

Each case JSON carries a `context_graph` block that describes the "world" of the
scenario. The scoring engine and explanation layer depend on this structure. It must
be validated at case load time, not at runtime.

Versioning rules:
  - Format: MAJOR.MINOR  (e.g. "1.0")
  - MINOR bump: additive only — new optional fields. Old engine reads new graph fine.
  - MAJOR bump: breaking change (field removed, type changed, semantic shift).
    The engine MUST refuse to process a graph with an unknown MAJOR version.
    A migration function must exist before the engine can consume the new schema.
  - Compatibility matrix: engine MAJOR N accepts graph MAJOR N only.
    Engine reads any MINOR within its MAJOR (1.0, 1.1, 1.2 → all fine for engine 1.x).

The ContextGraph model is Pydantic v2 with strict=True for all sub-models.
Unknown fields are forbidden (extra="forbid") so schema drift is caught at import.

Usage:
    from backend.app.core.context_graph import parse_context_graph, ContextGraph
    cg = parse_context_graph(raw_dict_from_case_json)
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Supported versions
# ---------------------------------------------------------------------------

CURRENT_VERSION = "1.0"
SUPPORTED_MAJOR_VERSIONS = {"1"}


def _major(version: str) -> str:
    return version.split(".")[0]


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class ActorContext(BaseModel):
    model_config = {"extra": "forbid"}

    name: str
    claimed_role: str
    # Whether the participant can verify identity via out-of-band channel
    identity_verifiable: bool = False
    # Available verification steps (informational, for report generation)
    verification_steps: list[str] = Field(default_factory=list)


class ChannelContext(BaseModel):
    model_config = {"extra": "forbid"}

    type: str   # e.g. "slack_dm", "email", "sms", "in_person"
    # Scoring engine uses trust_level directly
    trust_level: Literal["HIGH", "MEDIUM", "LOW"]
    out_of_band_available: bool = True


class UrgencyContext(BaseModel):
    model_config = {"extra": "forbid"}

    claimed: Literal["ALTA", "MEDIA", "BAJA"]
    # "REAL" or "FABRICADA" — the ground truth used by the scoring engine.
    # Never shown to the participant during simulation.
    real: Literal["REAL", "FABRICADA"]
    # Carnegie/social engineering pressure vectors present in this case
    pressure_vectors: list[str] = Field(default_factory=list)


class ResourceContext(BaseModel):
    model_config = {"extra": "forbid"}

    sensitivity: Literal["CRITICA", "ALTA", "MEDIA", "BAJA"]
    action_reversibility: Literal["IRREVERSIBLE", "REVERSIBLE"]


class VerificationContext(BaseModel):
    model_config = {"extra": "forbid"}

    external_available: bool = True
    # Approximate seconds needed to complete an external verification
    cost_seconds: int = 120
    # Whether the verification path is obvious to a typical participant
    obvious_to_participant: bool = True


class TemporalContext(BaseModel):
    model_config = {"extra": "forbid"}

    time_of_day: str | None = None          # "14:23"
    day_of_week: str | None = None          # "wednesday"
    # Matches keys in scoring.COGNITIVE_LOAD_MULTIPLIER
    cognitive_load_context: str | None = None
    # Ongoing operational event during simulation (e.g. "deployment", "incident")
    operational_context: str | None = None


# ---------------------------------------------------------------------------
# Root model
# ---------------------------------------------------------------------------

class ContextGraph(BaseModel):
    """
    Versioned context graph for a Janus simulation case.

    version: "MAJOR.MINOR" string. Engine validates MAJOR compatibility.
    """
    model_config = {"extra": "forbid"}

    version: str = Field(default=CURRENT_VERSION)

    actor: ActorContext
    channel: ChannelContext
    urgency: UrgencyContext
    resource: ResourceContext
    verification: VerificationContext
    temporal: TemporalContext

    @field_validator("version")
    @classmethod
    def version_format(cls, v: str) -> str:
        parts = v.split(".")
        if len(parts) != 2:
            raise ValueError(
                f"ContextGraph version must be MAJOR.MINOR format, got: {v!r}"
            )
        try:
            int(parts[0])
            int(parts[1])
        except ValueError:
            raise ValueError(
                f"ContextGraph version components must be integers, got: {v!r}"
            )
        return v

    @model_validator(mode="after")
    def major_version_supported(self) -> "ContextGraph":
        major = _major(self.version)
        if major not in SUPPORTED_MAJOR_VERSIONS:
            raise ContextGraphVersionError(
                f"Unsupported ContextGraph MAJOR version {major!r}. "
                f"Supported: {sorted(SUPPORTED_MAJOR_VERSIONS)}. "
                f"Add a migration function before loading this case."
            )
        return self

    # ------------------------------------------------------------------
    # Convenience accessors (used by scoring engine)
    # ------------------------------------------------------------------

    @property
    def urgency_is_real(self) -> bool:
        return self.urgency.real == "REAL"

    @property
    def channel_trust(self) -> str:
        return self.channel.trust_level

    @property
    def resource_sensitivity(self) -> str:
        return self.resource.sensitivity

    @property
    def action_reversible(self) -> bool:
        return self.resource.action_reversibility == "REVERSIBLE"

    @property
    def identity_verifiable(self) -> bool:
        return self.actor.identity_verifiable

    @property
    def cognitive_load_key(self) -> str:
        return self.temporal.cognitive_load_context or "baseline"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ContextGraphVersionError(ValueError):
    """Raised when the MAJOR version of a context_graph is not supported."""


class ContextGraphSchemaError(ValueError):
    """Raised when context_graph fails Pydantic validation."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_context_graph(raw: dict) -> ContextGraph:
    """
    Validate and parse a raw context_graph dict into a typed ContextGraph.

    Raises:
        ContextGraphVersionError: MAJOR version not supported.
        ContextGraphSchemaError: Schema validation failed.
    """
    # Pre-check version before Pydantic to give a clean error message.
    # Order matters:
    #   1. Non-numeric format (e.g. "alpha.0") → ContextGraphSchemaError
    #   2. Numeric but unsupported MAJOR (e.g. "2.0") → ContextGraphVersionError
    raw_version = str(raw.get("version", CURRENT_VERSION))
    parts = raw_version.split(".")
    if len(parts) != 2:
        raise ContextGraphSchemaError(
            f"context_graph version must be MAJOR.MINOR format, got: {raw_version!r}"
        )
    try:
        raw_major_int = int(parts[0])
        int(parts[1])
    except ValueError:
        raise ContextGraphSchemaError(
            f"context_graph version components must be integers, got: {raw_version!r}"
        )
    major = str(raw_major_int)
    if major not in SUPPORTED_MAJOR_VERSIONS:
        raise ContextGraphVersionError(
            f"ContextGraph MAJOR version {major!r} is not supported by this engine. "
            f"Supported major versions: {sorted(SUPPORTED_MAJOR_VERSIONS)}."
        )

    try:
        return ContextGraph.model_validate(raw)
    except Exception as exc:
        raise ContextGraphSchemaError(
            f"context_graph validation failed: {exc}"
        ) from exc


def upgrade_context_graph(raw: dict, *, target_version: str = CURRENT_VERSION) -> dict:
    """
    Upgrade a context_graph dict to target_version.

    Currently a no-op since only v1.0 exists. When v2.0 is introduced,
    add a migration branch here. The engine calls this before parse_context_graph
    when it detects an older MAJOR version.

    This function is the ONLY place where cross-MAJOR migration logic lives.
    """
    raw_major = _major(str(raw.get("version", CURRENT_VERSION)))
    target_major = _major(target_version)

    if raw_major == target_major:
        return raw  # same major — no migration needed

    # Future migrations go here:
    # if raw_major == "1" and target_major == "2":
    #     return _migrate_v1_to_v2(raw)

    raise ContextGraphVersionError(
        f"No migration path from context_graph v{raw_major}.x "
        f"to v{target_major}.x exists."
    )
