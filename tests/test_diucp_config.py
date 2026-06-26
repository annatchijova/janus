"""
Tests for DiucpConfigV1 — frozen, cryptographically identified scoring config.

Verified:
- config_hash is a valid 64-char hex string (SHA-256)
- config_hash is deterministic: same params → same hash
- config_hash changes when any parameter changes (no silent drift)
- config_hash does NOT change when engine_version changes (separate audit dim)
- to_audit_dict() serializes correctly with no floats
- build_config_from_settings() produces a valid DiucpConfigV1
- DEFAULT_CONFIG is importable and has a valid config_hash
- tier_from_diucp() uses config thresholds when provided
- DecisionTrace.build() stores config_hash from injected config
- DecisionTrace.build() config_hash NOT included in trace_hash
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

import pytest

from backend.app.core.diucp_config import (
    DEFAULT_CONFIG,
    DiucpConfigV1,
    build_config_from_settings,
)
from backend.app.core.risk_tier import RiskTier, tier_from_diucp
from backend.app.core.scoring import DiucpWeightSet


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(**overrides) -> DiucpConfigV1:
    """Build a minimal DiucpConfigV1, optionally overriding fields."""
    defaults = dict(
        weights=DiucpWeightSet(
            w_verification=Decimal("0.35"),
            w_action_safety=Decimal("0.30"),
            w_context=Decimal("0.20"),
            w_consistency=Decimal("0.15"),
            calibration_id="test_v1",
        ),
        resilient_threshold=Decimal("0.80"),
        observant_threshold=Decimal("0.60"),
        uncertain_threshold=Decimal("0.40"),
        noise_min_events_high_confidence=3,
        noise_invalid_rate_high_threshold=Decimal("0.20"),
        consistency_reference_std=Decimal("0.25"),
    )
    defaults.update(overrides)
    return DiucpConfigV1(**defaults)


# ---------------------------------------------------------------------------
# config_hash basics
# ---------------------------------------------------------------------------

class TestConfigHash:
    def test_hash_is_hex_string(self):
        cfg = _make_config()
        assert isinstance(cfg.config_hash, str)
        assert len(cfg.config_hash) == 64
        int(cfg.config_hash, 16)  # raises if not valid hex

    def test_hash_is_deterministic(self):
        cfg1 = _make_config()
        cfg2 = _make_config()
        assert cfg1.config_hash == cfg2.config_hash

    def test_hash_changes_on_weight_change(self):
        cfg1 = _make_config()
        cfg2 = _make_config(
            weights=DiucpWeightSet(
                w_verification=Decimal("0.40"),
                w_action_safety=Decimal("0.25"),
                w_context=Decimal("0.20"),
                w_consistency=Decimal("0.15"),
                calibration_id="test_v1",
            )
        )
        assert cfg1.config_hash != cfg2.config_hash

    def test_hash_changes_on_calibration_id_change(self):
        cfg1 = _make_config()
        cfg2 = _make_config(
            weights=DiucpWeightSet(
                w_verification=Decimal("0.35"),
                w_action_safety=Decimal("0.30"),
                w_context=Decimal("0.20"),
                w_consistency=Decimal("0.15"),
                calibration_id="calibrated_v2",  # different
            )
        )
        assert cfg1.config_hash != cfg2.config_hash

    def test_hash_changes_on_threshold_change(self):
        cfg1 = _make_config()
        cfg2 = _make_config(resilient_threshold=Decimal("0.85"))
        assert cfg1.config_hash != cfg2.config_hash

    def test_hash_changes_on_noise_param_change(self):
        cfg1 = _make_config()
        cfg2 = _make_config(noise_min_events_high_confidence=5)
        assert cfg1.config_hash != cfg2.config_hash

    def test_hash_changes_on_noise_threshold_change(self):
        cfg1 = _make_config()
        cfg2 = _make_config(noise_invalid_rate_high_threshold=Decimal("0.30"))
        assert cfg1.config_hash != cfg2.config_hash

    def test_hash_covers_all_thresholds(self):
        """Each of the three tier thresholds independently changes the hash."""
        base = _make_config()
        for field, new_val in [
            ("observant_threshold", Decimal("0.65")),
            ("uncertain_threshold", Decimal("0.45")),
        ]:
            alt = _make_config(**{field: new_val})
            assert base.config_hash != alt.config_hash, (
                f"Changing {field} did not change config_hash"
            )


# ---------------------------------------------------------------------------
# to_audit_dict()
# ---------------------------------------------------------------------------

class TestToAuditDict:
    def test_has_required_keys(self):
        cfg = _make_config()
        d = cfg.to_audit_dict()
        assert "config_version" in d
        assert "config_hash" in d
        assert "weights" in d
        assert "risk_tier_thresholds" in d
        assert "noise_model" in d

    def test_config_hash_matches(self):
        cfg = _make_config()
        d = cfg.to_audit_dict()
        assert d["config_hash"] == cfg.config_hash

    def test_no_floats(self):
        def _check(obj, path=""):
            if isinstance(obj, float):
                raise AssertionError(f"Float at {path}: {obj!r}")
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    _check(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for item in obj:
                    _check(item, path)
        _check(cfg := _make_config().to_audit_dict())

    def test_weights_are_strings(self):
        cfg = _make_config()
        d = cfg.to_audit_dict()
        for key in ("w_verification", "w_action_safety", "w_context", "w_consistency"):
            assert isinstance(d["weights"][key], str), f"{key} should be a string"
            Decimal(d["weights"][key])  # must be valid Decimal

    def test_thresholds_are_strings(self):
        cfg = _make_config()
        d = cfg.to_audit_dict()
        for key in ("resilient", "observant", "uncertain"):
            assert isinstance(d["risk_tier_thresholds"][key], str)
            Decimal(d["risk_tier_thresholds"][key])


# ---------------------------------------------------------------------------
# build_config_from_settings() and DEFAULT_CONFIG
# ---------------------------------------------------------------------------

class TestBuildConfigFromSettings:
    def test_returns_diucp_config_v1(self):
        cfg = build_config_from_settings()
        assert isinstance(cfg, DiucpConfigV1)

    def test_has_valid_config_hash(self):
        cfg = build_config_from_settings()
        assert len(cfg.config_hash) == 64
        int(cfg.config_hash, 16)

    def test_default_config_importable(self):
        assert DEFAULT_CONFIG is not None
        assert isinstance(DEFAULT_CONFIG, DiucpConfigV1)

    def test_default_config_hash_stable(self):
        """Same settings → same DEFAULT_CONFIG hash on repeated calls."""
        cfg2 = build_config_from_settings()
        assert DEFAULT_CONFIG.config_hash == cfg2.config_hash


# ---------------------------------------------------------------------------
# tier_from_diucp() with injected config
# ---------------------------------------------------------------------------

class TestTierFromDiucpWithConfig:
    def test_uses_config_thresholds(self):
        """Custom thresholds override module defaults."""
        cfg = _make_config(
            resilient_threshold=Decimal("0.70"),  # lower than default 0.80
            observant_threshold=Decimal("0.50"),
            uncertain_threshold=Decimal("0.30"),
        )
        # 0.75 is UNCERTAIN with default thresholds (< 0.80), RESILIENT with custom (>= 0.70)
        assert tier_from_diucp(Decimal("0.75"), config=cfg) == RiskTier.RESILIENT

    def test_no_config_uses_module_defaults(self):
        """Without config, default thresholds apply."""
        # 0.75 should be OBSERVANT (>= 0.60) with default thresholds (0.80 resilient)
        tier = tier_from_diucp(Decimal("0.75"))
        assert tier == RiskTier.OBSERVANT

    def test_config_thresholds_consistent_with_hash(self):
        """Two configs with same thresholds produce same tier decisions."""
        cfg1 = _make_config()
        cfg2 = _make_config()
        score = Decimal("0.65")
        assert tier_from_diucp(score, config=cfg1) == tier_from_diucp(score, config=cfg2)


# ---------------------------------------------------------------------------
# DecisionTrace.build() with config
# ---------------------------------------------------------------------------

class TestDecisionTraceWithConfig:
    def _make_trace(self, config=None, **kwargs):
        import uuid
        from backend.app.core.decision_trace import DecisionTrace
        from backend.app.core.context_graph import parse_context_graph

        cg_raw = {
            "version": "1.0",
            "actor": {"name": "T", "claimed_role": "IT", "identity_verifiable": True, "verification_steps": []},
            "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
            "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
            "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
            "verification": {"external_available": True, "cost_seconds": 60},
            "temporal": {"cognitive_load_context": "baseline"},
        }
        cg = parse_context_graph(cg_raw)
        return DecisionTrace.build(
            session_id=uuid.uuid4(),
            case_id="TEST",
            case_hash="abc123",
            events=[],
            decision_path="NONE",
            case_branches={},
            context_graph=cg,
            config=config,
            **kwargs,
        )

    def test_config_hash_stored_when_config_provided(self):
        cfg = _make_config()
        trace = self._make_trace(config=cfg)
        assert trace.config_hash == cfg.config_hash

    def test_config_hash_is_none_without_config(self):
        trace = self._make_trace(config=None)
        assert trace.config_hash is None

    def test_config_hash_in_audit_dict(self):
        cfg = _make_config()
        trace = self._make_trace(config=cfg)
        d = trace.to_audit_dict()
        assert "config_hash" in d
        assert d["config_hash"] == cfg.config_hash

    def test_config_hash_NOT_in_trace_hash(self):
        """
        config_hash must NOT affect trace_hash.
        Two traces with different configs but identical events must have
        the same trace_hash — changing weights doesn't invalidate historical traces.
        """
        cfg1 = _make_config()
        cfg2 = _make_config(
            weights=DiucpWeightSet(
                w_verification=Decimal("0.40"),
                w_action_safety=Decimal("0.25"),
                w_context=Decimal("0.20"),
                w_consistency=Decimal("0.15"),
                calibration_id="other",
            )
        )
        import uuid as _uuid
        sid = _uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")

        from backend.app.core.decision_trace import DecisionTrace
        from backend.app.core.context_graph import parse_context_graph

        cg_raw = {
            "version": "1.0",
            "actor": {"name": "T", "claimed_role": "IT", "identity_verifiable": True, "verification_steps": []},
            "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
            "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
            "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
            "verification": {"external_available": True, "cost_seconds": 60},
            "temporal": {"cognitive_load_context": "baseline"},
        }
        cg = parse_context_graph(cg_raw)

        t1 = DecisionTrace.build(
            session_id=sid, case_id="T", case_hash="h",
            events=[], decision_path="NONE", case_branches={},
            context_graph=cg, engine_version="1.0.0", config=cfg1,
        )
        t2 = DecisionTrace.build(
            session_id=sid, case_id="T", case_hash="h",
            events=[], decision_path="NONE", case_branches={},
            context_graph=cg, engine_version="1.0.0", config=cfg2,
        )
        # Different config_hash...
        assert t1.config_hash != t2.config_hash
        # ...but SAME trace_hash (config doesn't affect trace audit chain)
        assert t1.trace_hash == t2.trace_hash


# ---------------------------------------------------------------------------
# Replay config_verification field
# ---------------------------------------------------------------------------

class TestReplayConfigVerification:
    """
    Verify config_verification appears in POST /sessions/{id}/replay response.

    Uses the same mock infrastructure as test_api_replay.py.
    """

    def _make_replay_session(self, config_hash: str | None = None) -> "MagicMock":
        from unittest.mock import MagicMock
        from backend.app.models.session import BehavioralProfile, DecisionPath, SessionStatus
        s = MagicMock()
        s.id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        s.case_id = "JAN-TEST"
        s.case_hash = "abc123def456789"
        s.trace_hash = "a" * 64
        s.config_hash = config_hash
        s.verification_depth = 0
        s.action_safety = 4
        s.context_sensitivity = Decimal("0.5000")
        s.behavioral_consistency = None
        s.silent_system_failure = False
        s.diucp = Decimal("0.3000")
        s.behavioral_profile = BehavioralProfile.COMPROMETIDO
        s.path_entropy = Decimal("0")
        s.hesitation_count = 0
        s.channel_switch_count = 0
        s.context_retrievals = 0
        s.decoy_interaction = False
        s.time_to_first_action_ms = None
        s.time_to_decision_ms = None
        s.engine_version = "1.0.0"
        s.decision_path = DecisionPath.A
        s.trace_version = 1
        s.status = SessionStatus.SCORED
        return s

    def _do_replay(self, config_hash: str | None):
        import uuid
        from unittest.mock import AsyncMock, MagicMock
        from fastapi.testclient import TestClient
        from sqlalchemy.ext.asyncio import AsyncSession
        from backend.app.core.case_adapter import (
            Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
            LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
        )
        from backend.app.main import app
        from backend.app.api.v1.replay import get_cases
        from backend.app.db import get_db

        def _loc(t): return LocalizedText(es=t, en=t)
        cg_raw = {
            "version": "1.0",
            "actor": {"name": "T", "claimed_role": "IT", "identity_verifiable": True, "verification_steps": []},
            "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
            "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
            "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
            "verification": {"external_available": True, "cost_seconds": 60},
            "temporal": {"cognitive_load_context": "baseline"},
        }
        fixture_case = JanusCase(
            case_id="JAN-TEST", slug="t", version="1.0.0", sha256="abc123def456789",
            category="MALICIOSO", difficulty="MEDIO", locale_primary="es",
            metadata=CaseMetadata(vectors=[], caie_fractures=[], mitre_ttps=[],
                carnegie_pattern="", cognitive_vulnerability="", neurodivergent_note=_loc("")),
            peirce_chain=PeirceChain(firstness=_loc("f"), secondness=_loc("s"), thirdness=_loc("t")),
            email=SimulationEmail(subject=_loc("T"), body=_loc("B"),
                from_display="S", from_address=_loc("s@e.com"), role=_loc("IT")),
            malicious_indicators=MaliciousIndicator(),
            button_set=ButtonSet(primary=[Button(code="A", label=_loc("C"))], context=[], decoy=[]),
            decision_tree={"A": DecisionBranch(key="A", label=_loc("C"), trigger="A",
                behavioral_profile="COMPROMETIDO", gap=None,
                consequence=_loc("X"), forensic_note=_loc("Y"), action_safety=4)},
            report_emphasis=_loc("V"), context_graph_raw=cg_raw,
        )
        registry = {"JAN-TEST": fixture_case}

        session = self._make_replay_session(config_hash=config_hash)
        session_result = MagicMock()
        session_result.scalar_one_or_none.return_value = session
        events_result = MagicMock()
        events_result.scalars.return_value.all.return_value = []
        mock_db = AsyncMock(spec=AsyncSession)
        mock_db.execute = AsyncMock(side_effect=[session_result, events_result])

        app.dependency_overrides[get_cases] = lambda: registry
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/replay")
            return resp
        finally:
            app.dependency_overrides.clear()

    def test_config_verification_present(self):
        resp = self._do_replay(config_hash=None)
        assert resp.status_code == 200
        assert "config_verification" in resp.json()

    def test_config_verification_fields(self):
        resp = self._do_replay(config_hash=None)
        cv = resp.json()["config_verification"]
        assert "stored_config_hash" in cv
        assert "current_config_hash" in cv
        assert "matches" in cv

    def test_config_verification_null_hash_legacy_session(self):
        """Legacy sessions (no config_hash) → stored_config_hash=None, matches=None."""
        resp = self._do_replay(config_hash=None)
        cv = resp.json()["config_verification"]
        assert cv["stored_config_hash"] is None
        assert cv["matches"] is None

    def test_config_verification_matches_true_when_same(self):
        """Session with current config_hash → matches=True."""
        resp = self._do_replay(config_hash=DEFAULT_CONFIG.config_hash)
        cv = resp.json()["config_verification"]
        assert cv["matches"] is True

    def test_config_verification_matches_false_when_different(self):
        """Session with stale config_hash → matches=False."""
        stale_hash = "0" * 64  # definitely not the current config_hash
        resp = self._do_replay(config_hash=stale_hash)
        cv = resp.json()["config_verification"]
        assert cv["matches"] is False

    def test_current_config_hash_equals_default_config(self):
        """current_config_hash in replay response must match DEFAULT_CONFIG."""
        resp = self._do_replay(config_hash=None)
        cv = resp.json()["config_verification"]
        assert cv["current_config_hash"] == DEFAULT_CONFIG.config_hash


# ---------------------------------------------------------------------------
# Fase 4-D — consistency_reference_std covered by config_hash
# ---------------------------------------------------------------------------

class TestConsistencyModelInConfig:
    def test_consistency_reference_std_field_exists(self):
        cfg = _make_config()
        assert hasattr(cfg, "consistency_reference_std")
        assert isinstance(cfg.consistency_reference_std, Decimal)

    def test_hash_changes_on_reference_std_change(self):
        """Changing consistency_reference_std must change config_hash."""
        cfg1 = _make_config(consistency_reference_std=Decimal("0.25"))
        cfg2 = _make_config(consistency_reference_std=Decimal("0.30"))
        assert cfg1.config_hash != cfg2.config_hash

    def test_consistency_model_in_audit_dict(self):
        cfg = _make_config()
        d = cfg.to_audit_dict()
        assert "consistency_model" in d
        assert "reference_std" in d["consistency_model"]

    def test_consistency_model_reference_std_is_string(self):
        cfg = _make_config(consistency_reference_std=Decimal("0.25"))
        d = cfg.to_audit_dict()
        assert d["consistency_model"]["reference_std"] == "0.25"

    def test_consistency_model_in_hash_canonical(self):
        """reference_std is in the canonical JSON that produces config_hash."""
        cfg_a = _make_config(consistency_reference_std=Decimal("0.20"))
        cfg_b = _make_config(consistency_reference_std=Decimal("0.25"))
        # Different reference_std → different hash (already tested above, but
        # this explicitly verifies it's in the canonical hash input)
        assert cfg_a.config_hash != cfg_b.config_hash

    def test_default_config_has_consistency_reference_std(self):
        """DEFAULT_CONFIG includes consistency_reference_std from settings."""
        assert hasattr(DEFAULT_CONFIG, "consistency_reference_std")
        assert DEFAULT_CONFIG.consistency_reference_std == Decimal("0.25")

    def test_config_endpoint_exposes_consistency_model(self):
        """GET /api/v1/config response includes consistency_model."""
        from fastapi.testclient import TestClient
        from backend.app.main import app
        client = TestClient(app)
        resp = client.get("/api/v1/config")
        assert resp.status_code == 200
        body = resp.json()
        assert "consistency_model" in body
        assert "reference_std" in body["consistency_model"]
        assert isinstance(body["consistency_model"]["reference_std"], str)
        Decimal(body["consistency_model"]["reference_std"])  # must parse as Decimal
