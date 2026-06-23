"""
Schema Version Registry — central authority for all Janus schema versions.

Every schema that participates in the closed deterministic loop has an entry here.
This module has zero dependencies on other Janus modules.

Version format: MAJOR.MINOR.PATCH (PEP 440 / semver)
  PATCH: backward-compatible bug fixes to validation rules only.
  MINOR: additive fields (new optional fields, new enum values).
        Old engine READS new schema. New engine reads old schema.
  MAJOR: breaking change. Old engine MUST refuse new schema.
        A migration function must exist before loading cross-MAJOR data.

ContextGraph uses MAJOR.MINOR (no PATCH) — inherited from its own module.

Compatibility modes:
  strict   — exact version match required
  backward — engine reads schemas with same MAJOR, any MINOR/PATCH
  hybrid   — engine reads schemas one MAJOR behind with explicit migration

The `check_compatibility` function is the single gate used by all loaders.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# ---------------------------------------------------------------------------
# Version type
# ---------------------------------------------------------------------------

@dataclass(frozen=True, order=True)
class SchemaVersion:
    major: int
    minor: int
    patch: int = 0

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @classmethod
    def parse(cls, s: str) -> "SchemaVersion":
        """Parse "MAJOR.MINOR" or "MAJOR.MINOR.PATCH" string."""
        parts = s.split(".")
        if len(parts) not in (2, 3):
            raise ValueError(f"Invalid schema version: {s!r}")
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            raise ValueError(f"Schema version components must be integers: {s!r}")
        if len(nums) == 2:
            return cls(nums[0], nums[1])
        return cls(nums[0], nums[1], nums[2])

    def is_compatible_with(
        self,
        producer: "SchemaVersion",
        mode: Literal["strict", "backward", "hybrid"] = "backward",
    ) -> bool:
        """
        Check whether this engine version can consume data produced at `producer`.

        self    = engine (consumer) version
        producer = schema version found in the data

        backward (default): engine reads data with same MAJOR, any MINOR/PATCH.
            Engine at 1.3.0 reads data at 1.0.0, 1.1.0, 1.2.0, 1.3.0.
            Engine at 1.0.0 CANNOT read data at 1.3.0 (producer is ahead).
        strict: exact match required.
        hybrid: engine reads data one MAJOR behind with explicit migration.
        """
        if mode == "strict":
            return self == producer
        if mode == "backward":
            if self.major != producer.major:
                return False
            # Engine must be >= producer (we can read older data, not newer)
            return self >= producer
        if mode == "hybrid":
            if self.major == producer.major:
                return self >= producer
            if self.major == producer.major + 1:
                return True  # migration path assumed to exist
            return False
        return False


# ---------------------------------------------------------------------------
# Registry — source of truth for current versions
# ---------------------------------------------------------------------------

CompatibilityMode = Literal["strict", "backward", "hybrid"]


@dataclass(frozen=True)
class SchemaSpec:
    """Specification for one schema in the registry."""
    name: str
    current: SchemaVersion
    compatibility_mode: CompatibilityMode


REGISTRY: dict[str, SchemaSpec] = {
    "case": SchemaSpec(
        name="case",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="backward",
    ),
    "raw_event": SchemaSpec(
        name="raw_event",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="backward",
    ),
    "canonical_event": SchemaSpec(
        name="canonical_event",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="backward",
    ),
    "context_graph": SchemaSpec(
        name="context_graph",
        current=SchemaVersion(1, 0),   # MAJOR.MINOR only
        compatibility_mode="backward",
    ),
    "diucp_spec": SchemaSpec(
        name="diucp_spec",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="strict",   # DIUCP must match exactly — axis semantics cannot silently drift
    ),
    "decision_trace": SchemaSpec(
        name="decision_trace",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="backward",
    ),
    # ---------------------------------------------------------------------------
    # Public API session schema (Fase 4 — stable customer-facing contract)
    # ---------------------------------------------------------------------------
    # FIELD FREEZING RULE (non-negotiable):
    #   PATCH: validation-only fixes. No field changes.
    #   MINOR: additive optional fields only. Never remove or rename.
    #   MAJOR: any field removal, rename, or semantic change → new "v2" route.
    # Once 1.0.0 ships, GET /sessions/{id} must honor v1 forever.
    # New fields go in as optional with defaults. Breaking changes go to v2.
    "session_public": SchemaSpec(
        name="session_public",
        current=SchemaVersion(1, 0, 0),
        compatibility_mode="backward",
    ),
}

# Convenience accessors
DIUCP_SPEC_VERSION: str = str(REGISTRY["diucp_spec"].current)
DECISION_TRACE_VERSION: str = str(REGISTRY["decision_trace"].current)
EVENT_SCHEMA_VERSION: str = str(REGISTRY["canonical_event"].current)
SESSION_PUBLIC_SCHEMA_VERSION: str = str(REGISTRY["session_public"].current)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class SchemaVersionError(ValueError):
    """Raised when a schema version is incompatible with the current engine."""


def get_current(schema_name: str) -> SchemaVersion:
    """Return the current version for a registered schema."""
    if schema_name not in REGISTRY:
        raise KeyError(f"Unknown schema {schema_name!r}. Registered: {list(REGISTRY)}")
    return REGISTRY[schema_name].current


def check_compatibility(
    schema_name: str,
    producer_version: str,
) -> None:
    """
    Raise SchemaVersionError if producer_version is incompatible with the
    current engine version for this schema.

    This is the single gate called by all loaders. It enforces the no-hidden-drift rule.

    Args:
        schema_name: Key in REGISTRY (e.g. "diucp_spec").
        producer_version: Version string found in the data (e.g. "1.0.0").

    Raises:
        SchemaVersionError: Incompatible version.
        KeyError: Unknown schema name.
    """
    spec = REGISTRY[schema_name]
    try:
        producer = SchemaVersion.parse(producer_version)
    except ValueError as e:
        raise SchemaVersionError(str(e)) from e

    if not spec.current.is_compatible_with(producer, mode=spec.compatibility_mode):
        raise SchemaVersionError(
            f"Schema {schema_name!r}: engine at {spec.current} cannot consume "
            f"data produced at {producer} "
            f"(mode={spec.compatibility_mode!r})."
        )
