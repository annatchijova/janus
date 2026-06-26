"""
Tests for GET /api/v1/config.

Contract verified:
- 200 with no DB access
- engine_version present and non-empty
- config_hash is 64-char lowercase hex
- config_hash matches DEFAULT_CONFIG.config_hash
- weights, risk_tier_thresholds, noise_model all present
- no floats anywhere in the response
- weight values are strings (Decimal-safe)
- risk_tier_threshold values are strings (Decimal-safe)
- response is stable across repeated calls (same config_hash)
- config_version matches CONFIG_VERSION constant
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.diucp_config import DEFAULT_CONFIG
from backend.app.core.schema_version import DIUCP_SPEC_VERSION


HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _check_no_floats(obj, path: str = "") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Float found at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Basic contract
# ---------------------------------------------------------------------------

class TestConfigBasic:
    def test_returns_200(self, client):
        resp = client.get("/api/v1/config")
        assert resp.status_code == 200

    def test_no_floats(self, client):
        resp = client.get("/api/v1/config")
        _check_no_floats(resp.json())

    def test_content_type_json(self, client):
        resp = client.get("/api/v1/config")
        assert "application/json" in resp.headers["content-type"]


# ---------------------------------------------------------------------------
# engine_version
# ---------------------------------------------------------------------------

class TestEngineVersion:
    def test_engine_version_present(self, client):
        resp = client.get("/api/v1/config")
        assert "engine_version" in resp.json()

    def test_engine_version_nonempty(self, client):
        resp = client.get("/api/v1/config")
        assert resp.json()["engine_version"] != ""

    def test_engine_version_matches_spec_constant(self, client):
        resp = client.get("/api/v1/config")
        assert resp.json()["engine_version"] == DIUCP_SPEC_VERSION


# ---------------------------------------------------------------------------
# config_hash
# ---------------------------------------------------------------------------

class TestConfigHash:
    def test_config_hash_present(self, client):
        resp = client.get("/api/v1/config")
        assert "config_hash" in resp.json()

    def test_config_hash_is_hex64(self, client):
        resp = client.get("/api/v1/config")
        h = resp.json()["config_hash"]
        assert HEX64.match(h), f"config_hash not 64-char hex: {h!r}"

    def test_config_hash_matches_default_config(self, client):
        resp = client.get("/api/v1/config")
        assert resp.json()["config_hash"] == DEFAULT_CONFIG.config_hash

    def test_config_hash_stable_across_calls(self, client):
        h1 = client.get("/api/v1/config").json()["config_hash"]
        h2 = client.get("/api/v1/config").json()["config_hash"]
        assert h1 == h2


# ---------------------------------------------------------------------------
# config_version
# ---------------------------------------------------------------------------

class TestConfigVersion:
    def test_config_version_present(self, client):
        resp = client.get("/api/v1/config")
        assert "config_version" in resp.json()

    def test_config_version_nonempty(self, client):
        resp = client.get("/api/v1/config")
        assert resp.json()["config_version"] != ""

    def test_config_version_matches_constant(self, client):
        from backend.app.core.diucp_config import CONFIG_VERSION
        resp = client.get("/api/v1/config")
        assert resp.json()["config_version"] == CONFIG_VERSION


# ---------------------------------------------------------------------------
# weights
# ---------------------------------------------------------------------------

class TestWeights:
    def _weights(self, client) -> dict:
        return client.get("/api/v1/config").json()["weights"]

    def test_weights_present(self, client):
        resp = client.get("/api/v1/config")
        assert "weights" in resp.json()

    def test_weights_has_required_keys(self, client):
        w = self._weights(client)
        assert "w_verification" in w
        assert "w_action_safety" in w
        assert "w_context" in w
        assert "w_consistency" in w
        assert "calibration_id" in w

    def test_weight_values_are_strings(self, client):
        """Decimal weights must be serialized as strings, not floats."""
        w = self._weights(client)
        for key in ("w_verification", "w_action_safety", "w_context", "w_consistency"):
            assert isinstance(w[key], str), f"{key} is not a string: {w[key]!r}"

    def test_calibration_id_is_string(self, client):
        w = self._weights(client)
        assert isinstance(w["calibration_id"], str)

    def test_weights_match_default_config(self, client):
        w = self._weights(client)
        dw = DEFAULT_CONFIG.weights
        assert w["w_verification"] == str(dw.w_verification)
        assert w["w_action_safety"] == str(dw.w_action_safety)
        assert w["w_context"] == str(dw.w_context)
        assert w["w_consistency"] == str(dw.w_consistency)
        assert w["calibration_id"] == dw.calibration_id


# ---------------------------------------------------------------------------
# risk_tier_thresholds
# ---------------------------------------------------------------------------

class TestRiskTierThresholds:
    def _thresholds(self, client) -> dict:
        return client.get("/api/v1/config").json()["risk_tier_thresholds"]

    def test_risk_tier_thresholds_present(self, client):
        resp = client.get("/api/v1/config")
        assert "risk_tier_thresholds" in resp.json()

    def test_risk_tier_thresholds_has_required_keys(self, client):
        t = self._thresholds(client)
        assert "resilient" in t
        assert "observant" in t
        assert "uncertain" in t

    def test_threshold_values_are_strings(self, client):
        t = self._thresholds(client)
        for key in ("resilient", "observant", "uncertain"):
            assert isinstance(t[key], str), f"{key} is not a string: {t[key]!r}"

    def test_thresholds_match_default_config(self, client):
        t = self._thresholds(client)
        assert t["resilient"] == str(DEFAULT_CONFIG.resilient_threshold)
        assert t["observant"] == str(DEFAULT_CONFIG.observant_threshold)
        assert t["uncertain"] == str(DEFAULT_CONFIG.uncertain_threshold)


# ---------------------------------------------------------------------------
# noise_model
# ---------------------------------------------------------------------------

class TestNoiseModel:
    def _noise(self, client) -> dict:
        return client.get("/api/v1/config").json()["noise_model"]

    def test_noise_model_present(self, client):
        resp = client.get("/api/v1/config")
        assert "noise_model" in resp.json()

    def test_noise_model_has_required_keys(self, client):
        n = self._noise(client)
        assert "min_events_high_confidence" in n
        assert "invalid_rate_high_threshold" in n

    def test_min_events_is_int(self, client):
        n = self._noise(client)
        assert isinstance(n["min_events_high_confidence"], int)

    def test_invalid_rate_threshold_is_string(self, client):
        n = self._noise(client)
        assert isinstance(n["invalid_rate_high_threshold"], str)

    def test_noise_model_matches_default_config(self, client):
        n = self._noise(client)
        assert n["min_events_high_confidence"] == DEFAULT_CONFIG.noise_min_events_high_confidence
        assert n["invalid_rate_high_threshold"] == str(DEFAULT_CONFIG.noise_invalid_rate_high_threshold)


# ---------------------------------------------------------------------------
# consistency_model
# ---------------------------------------------------------------------------

class TestConsistencyModel:
    def _cm(self, client) -> dict:
        return client.get("/api/v1/config").json()["consistency_model"]

    def test_consistency_model_present(self, client):
        resp = client.get("/api/v1/config")
        assert "consistency_model" in resp.json()

    def test_consistency_model_has_reference_std(self, client):
        cm = self._cm(client)
        assert "reference_std" in cm

    def test_reference_std_is_string(self, client):
        cm = self._cm(client)
        assert isinstance(cm["reference_std"], str)

    def test_reference_std_parseable_as_decimal(self, client):
        from decimal import Decimal
        cm = self._cm(client)
        Decimal(cm["reference_std"])  # must not raise

    def test_reference_std_matches_default_config(self, client):
        cm = self._cm(client)
        assert cm["reference_std"] == str(DEFAULT_CONFIG.consistency_reference_std)
