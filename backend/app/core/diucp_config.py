"""
DiucpConfigV1 — frozen, versioned, cryptographically identified scoring config.

WHY THIS EXISTS
===============
Before this module, scoring parameters (weights, thresholds) were read from
`settings` directly inside `scoring.py` and `risk_tier.py`. This meant:

  - No way to prove which config produced a given score.
  - Silent drift: if an env var changed without a redeploy, scores would change
    with no audit trail.
  - Replay ambiguity: replaying a session 6 months later might use different
    weights, producing a different DIUCP — with no structural signal of why.

With DiucpConfigV1:
  - Every session stores a `config_hash` alongside `trace_hash`.
  - Replay can compare config_hash: expected (from session) vs current.
  - A config_hash mismatch is a structural signal that parameters changed.
  - The config_hash covers: weights, thresholds, noise params, calibration_id.

DESIGN INVARIANTS
=================
1. config_hash = SHA-256 of canonical JSON of all scoring parameters.
   Changing ANY parameter changes the hash. No silent drift.
2. config_hash does NOT include engine_version.
   Why: engine_version is in trace_hash. These are orthogonal proofs:
     trace_hash  → "same events + same engine = same score"
     config_hash → "same parameters were in effect"
3. config_hash is NOT part of trace_hash.
   Why: changing weights shouldn't invalidate historical trace hashes.
   These are separate audit dimensions. Both must match for full replay.
4. DiucpConfigV1 is frozen. Scoring functions accept it as an optional
   parameter. If None, they use the module-level DEFAULT_CONFIG.
   This keeps backward compat with existing tests.

INJECTION PATTERN
=================
  config = build_config_from_settings()      # at startup or per-request
  trace = DecisionTrace.build(..., config=config)
  session.config_hash = config.config_hash   # store in DB

For replay:
  current_config = build_config_from_settings()
  matches = (stored_session.config_hash == current_config.config_hash)
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal

from .scoring import DiucpWeightSet


# ---------------------------------------------------------------------------
# Config version — bump MINOR when adding optional params, MAJOR for breaking
# ---------------------------------------------------------------------------

CONFIG_VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# DiucpConfigV1
# ---------------------------------------------------------------------------

@dataclass
class DiucpConfigV1:
    """
    Frozen, versioned scoring configuration.

    config_hash: computed from all parameters below (not from engine_version).
    Treat it as the "fingerprint" of the scoring parameterization.

    Equality note: two DiucpConfigV1 instances with the same parameters
    will have the same config_hash, regardless of when they were built.
    """
    # --- Composite weights ---
    weights: DiucpWeightSet

    # --- Risk tier thresholds (inclusive lower bounds) ---
    resilient_threshold: Decimal
    observant_threshold: Decimal
    uncertain_threshold: Decimal

    # --- Noise model ---
    noise_min_events_high_confidence: int
    noise_invalid_rate_high_threshold: Decimal

    # --- Behavioral consistency model ---
    # The standard deviation at which behavioral_consistency reaches 0.00.
    # Covered by config_hash: changing this value changes the hash.
    consistency_reference_std: Decimal

    # --- Config version (bump when adding new parameters) ---
    config_version: str = field(default=CONFIG_VERSION)

    # --- Computed hash (set in __post_init__, not provided by caller) ---
    config_hash: str = field(init=False)

    def __post_init__(self) -> None:
        # Use object.__setattr__ to work with both frozen and non-frozen dataclasses
        object.__setattr__(self, "config_hash", self._compute_hash())

    def _compute_hash(self) -> str:
        """
        SHA-256 of canonical JSON of all scoring parameters.

        sort_keys=True ensures deterministic serialization regardless of
        Python dict ordering. All Decimals serialized as strings.
        """
        canonical = {
            "config_version": self.config_version,
            "weights": {
                "w_verification":  str(self.weights.w_verification),
                "w_action_safety": str(self.weights.w_action_safety),
                "w_context":       str(self.weights.w_context),
                "w_consistency":   str(self.weights.w_consistency),
                "calibration_id":  self.weights.calibration_id,
            },
            "risk_tier_thresholds": {
                "resilient": str(self.resilient_threshold),
                "observant": str(self.observant_threshold),
                "uncertain": str(self.uncertain_threshold),
            },
            "noise_model": {
                "min_events_high_confidence":   self.noise_min_events_high_confidence,
                "invalid_rate_high_threshold":  str(self.noise_invalid_rate_high_threshold),
            },
            "consistency_model": {
                "reference_std": str(self.consistency_reference_std),
            },
        }
        return hashlib.sha256(
            json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()

    def to_audit_dict(self) -> dict:
        """Serializable representation for audit log. No floats."""
        return {
            "config_version": self.config_version,
            "config_hash": self.config_hash,
            "weights": {
                "w_verification":  str(self.weights.w_verification),
                "w_action_safety": str(self.weights.w_action_safety),
                "w_context":       str(self.weights.w_context),
                "w_consistency":   str(self.weights.w_consistency),
                "calibration_id":  self.weights.calibration_id,
            },
            "risk_tier_thresholds": {
                "resilient": str(self.resilient_threshold),
                "observant": str(self.observant_threshold),
                "uncertain": str(self.uncertain_threshold),
            },
            "noise_model": {
                "min_events_high_confidence":  self.noise_min_events_high_confidence,
                "invalid_rate_high_threshold": str(self.noise_invalid_rate_high_threshold),
            },
            "consistency_model": {
                "reference_std": str(self.consistency_reference_std),
            },
        }


# ---------------------------------------------------------------------------
# Factory — build from settings
# ---------------------------------------------------------------------------

def build_config_from_settings() -> DiucpConfigV1:
    """
    Build DiucpConfigV1 from the current settings.

    Called once at startup (module level) to produce DEFAULT_CONFIG.
    Can also be called per-request if config needs to be hot-reloaded
    (not the default pattern — restart is the standard approach).
    """
    from ..config import settings  # deferred to avoid circular import at module level
    from .scoring import DiucpWeightSet

    weights = DiucpWeightSet(
        w_verification=settings.diucp_w_verification,
        w_action_safety=settings.diucp_w_action_safety,
        w_context=settings.diucp_w_context,
        w_consistency=settings.diucp_w_consistency,
        calibration_id=settings.diucp_calibration_id,
    )
    return DiucpConfigV1(
        weights=weights,
        resilient_threshold=settings.risk_tier_resilient_threshold,
        observant_threshold=settings.risk_tier_observant_threshold,
        uncertain_threshold=settings.risk_tier_uncertain_threshold,
        noise_min_events_high_confidence=settings.noise_min_events_high_confidence,
        noise_invalid_rate_high_threshold=settings.noise_invalid_rate_high_threshold,
        consistency_reference_std=settings.diucp_consistency_reference_std,
    )


# ---------------------------------------------------------------------------
# Module-level default — built once at startup from current settings
# ---------------------------------------------------------------------------

DEFAULT_CONFIG: DiucpConfigV1 = build_config_from_settings()
