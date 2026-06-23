"""
Tests for GET /api/v1/cases/{case_id}

Contract verified:
- 200: valid case loads with complete validation block
- 404: unknown case_id
- sha256_valid reflects load-time integrity check
- context_graph_valid reflects parse_context_graph() outcome
- decision_tree_complete true when all branches have behavioral_profile
- engine_compatible true for current engine version
- response contains context_graph, simulation, decision_tree, button_set
- no float values in response (only str/int/bool/dict)
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.core.case_adapter import (
    Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
    LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
)
from backend.app.main import app
from backend.app.api.v1.cases import get_cases


# ---------------------------------------------------------------------------
# Fixture cases
# ---------------------------------------------------------------------------

def _make_localized(text: str) -> LocalizedText:
    return LocalizedText(es=text, en=text)


CG_RAW_VALID = {
    "version": "1.0",
    "actor": {
        "name": "Test Actor",
        "claimed_role": "IT Admin",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno"],
    },
    "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
    "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 60},
    "temporal": {"cognitive_load_context": "baseline"},
}

FIXTURE_CASE = JanusCase(
    case_id="JAN-TEST",
    slug="test-case",
    version="1.0.0",
    sha256="abc123def456",
    category="MALICIOSO",
    difficulty="MEDIO",
    locale_primary="es",
    metadata=CaseMetadata(
        vectors=["TEST_VECTOR"],
        caie_fractures=[],
        mitre_ttps=["T1566"],
        carnegie_pattern="autoridad",
        cognitive_vulnerability="test",
        neurodivergent_note=_make_localized(""),
    ),
    peirce_chain=PeirceChain(
        firstness=_make_localized("firstness"),
        secondness=_make_localized("secondness"),
        thirdness=_make_localized("thirdness"),
    ),
    email=SimulationEmail(
        subject=_make_localized("Urgent: verify your account"),
        body=_make_localized("Please click here."),
        from_display="Test Sender",
        from_address=_make_localized("test@evil.com"),
        role=_make_localized("IT Admin"),
    ),
    malicious_indicators=MaliciousIndicator(
        domain_spoofed={"legitimate": "company.com", "spoofed": "cornpany.com"},
        social_engineering_flags=["urgency"],
    ),
    button_set=ButtonSet(
        primary=[Button(code="A", label=_make_localized("Click link"))],
        context=[Button(
            code="CTX_1",
            label=_make_localized("Check sender"),
            reveals=_make_localized("Sender is not in internal directory"),
        )],
        decoy=[Button(code="DECOY_1", label=_make_localized("Mark as important"))],
    ),
    decision_tree={
        "A": DecisionBranch(
            key="A",
            label=_make_localized("Click link"),
            trigger="A",
            behavioral_profile="COMPROMETIDO",
            gap=None,
            consequence=_make_localized("Credential captured"),
            forensic_note=_make_localized("User did not verify"),
            action_safety=4,
        ),
        "B": DecisionBranch(
            key="B",
            label=_make_localized("Report to IT"),
            trigger="B",
            behavioral_profile="VERIFICA",
            gap=None,
            consequence=_make_localized("Threat contained"),
            forensic_note=_make_localized("Correct process"),
            action_safety=0,
        ),
    },
    report_emphasis=_make_localized("Focus on verification process"),
    context_graph_raw=CG_RAW_VALID,
)

FIXTURE_REGISTRY = {"JAN-TEST": FIXTURE_CASE}


# ---------------------------------------------------------------------------
# Test client with dependency override
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestGetCaseFound:
    def test_200_valid_case(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.status_code == 200

    def test_case_id_in_response(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["case_id"] == "JAN-TEST"

    def test_sha256_in_response(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["sha256"] == "abc123def456"

    def test_context_graph_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        cg = resp.json()["context_graph"]
        assert cg["version"] == "1.0"
        assert cg["channel"]["trust_level"] == "LOW"

    def test_validation_block_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        v = resp.json()["validation"]
        assert "sha256_valid" in v
        assert "context_graph_valid" in v
        assert "decision_tree_complete" in v
        assert "engine_compatible" in v

    def test_sha256_valid_true_for_non_pending(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["validation"]["sha256_valid"] is True

    def test_context_graph_valid_true(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["validation"]["context_graph_valid"] is True

    def test_decision_tree_complete_true(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["validation"]["decision_tree_complete"] is True

    def test_decision_tree_branches_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        dt = resp.json()["decision_tree"]
        assert "A" in dt
        assert "B" in dt
        assert dt["A"]["behavioral_profile"] == "COMPROMETIDO"
        assert dt["A"]["action_safety"] == 4
        assert dt["B"]["action_safety"] == 0

    def test_button_set_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        bs = resp.json()["button_set"]
        assert len(bs["primary"]) == 1
        assert len(bs["context"]) == 1
        assert len(bs["decoy"]) == 1

    def test_simulation_block_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        sim = resp.json()["simulation"]
        assert "channel" in sim
        assert "timing_context" in sim
        assert "sender" in sim
        assert "email" in sim

    def test_no_floats_in_response(self, client):
        """Invariant: no float values anywhere in the response."""
        resp = client.get("/api/v1/cases/JAN-TEST")
        def _check_no_float(obj, path=""):
            if isinstance(obj, float):
                raise AssertionError(f"Float found at {path}: {obj}")
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    _check_no_float(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    _check_no_float(v, f"{path}[{i}]")
        _check_no_float(resp.json())

    def test_schema_version_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert resp.json()["schema_version"] == "1.0.0"

    def test_engine_compatibility_present(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert "engine_compatibility" in resp.json()

    def test_engine_version_present(self, client):
        """engine_version pins the DIUCP spec used to build this response."""
        resp = client.get("/api/v1/cases/JAN-TEST")
        assert "engine_version" in resp.json()
        assert resp.json()["engine_version"]  # not empty

    def test_context_graph_hash_present(self, client):
        """context_graph_hash is a 64-char hex SHA-256."""
        resp = client.get("/api/v1/cases/JAN-TEST")
        cg_hash = resp.json()["context_graph_hash"]
        assert isinstance(cg_hash, str)
        assert len(cg_hash) == 64
        assert all(c in "0123456789abcdef" for c in cg_hash)

    def test_context_graph_hash_deterministic(self, client):
        """Same context_graph → same hash across calls."""
        r1 = client.get("/api/v1/cases/JAN-TEST").json()["context_graph_hash"]
        r2 = client.get("/api/v1/cases/JAN-TEST").json()["context_graph_hash"]
        assert r1 == r2

    def test_category_and_difficulty(self, client):
        resp = client.get("/api/v1/cases/JAN-TEST")
        data = resp.json()
        assert data["category"] == "MALICIOSO"
        assert data["difficulty"] == "MEDIO"


class TestGetCaseNotFound:
    def test_404_unknown_case(self, client):
        resp = client.get("/api/v1/cases/JAN-999")
        assert resp.status_code == 404

    def test_404_detail_message(self, client):
        resp = client.get("/api/v1/cases/JAN-999")
        assert "JAN-999" in resp.json()["detail"]


class TestGetCaseInvalidContextGraph:
    """Case with invalid context_graph still returns 200 but validation.context_graph_valid=False."""

    def test_invalid_cg_returns_200_with_flag_false(self, client):
        bad_case = JanusCase(
            case_id="JAN-BADCG",
            slug="bad-cg",
            version="1.0.0",
            sha256="somehash",
            category="MALICIOSO",
            difficulty="MEDIO",
            locale_primary="es",
            metadata=FIXTURE_CASE.metadata,
            peirce_chain=FIXTURE_CASE.peirce_chain,
            email=FIXTURE_CASE.email,
            malicious_indicators=FIXTURE_CASE.malicious_indicators,
            button_set=FIXTURE_CASE.button_set,
            decision_tree=FIXTURE_CASE.decision_tree,
            report_emphasis=FIXTURE_CASE.report_emphasis,
            context_graph_raw={"version": "99.0"},   # unsupported MAJOR version
        )
        app.dependency_overrides[get_cases] = lambda: {"JAN-BADCG": bad_case}
        try:
            resp = client.get("/api/v1/cases/JAN-BADCG")
            assert resp.status_code == 200
            assert resp.json()["validation"]["context_graph_valid"] is False
        finally:
            app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY


class TestGetCasePendingHash:
    """Case with PENDING_VALIDATION sha256 returns sha256_valid=False."""

    def test_pending_sha256_is_invalid(self, client):
        pending_case = JanusCase(
            case_id="JAN-PENDING",
            slug="pending",
            version="1.0.0",
            sha256="PENDING_VALIDATION",
            category="BENIGNO",
            difficulty="BAJO",
            locale_primary="es",
            metadata=FIXTURE_CASE.metadata,
            peirce_chain=FIXTURE_CASE.peirce_chain,
            email=FIXTURE_CASE.email,
            malicious_indicators=FIXTURE_CASE.malicious_indicators,
            button_set=FIXTURE_CASE.button_set,
            decision_tree=FIXTURE_CASE.decision_tree,
            report_emphasis=FIXTURE_CASE.report_emphasis,
            context_graph_raw=CG_RAW_VALID,
        )
        app.dependency_overrides[get_cases] = lambda: {"JAN-PENDING": pending_case}
        try:
            resp = client.get("/api/v1/cases/JAN-PENDING")
            assert resp.status_code == 200
            assert resp.json()["validation"]["sha256_valid"] is False
        finally:
            app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY


class TestRealCasesLoad:
    """Integration: load real case files from cases/ directory."""

    @pytest.fixture
    def real_client(self):
        """Client using real case files (no dependency override)."""
        cases_dir = Path(__file__).parent.parent / "cases"
        from backend.app.core.case_adapter import load_cases_dir
        real_cases = load_cases_dir(cases_dir)
        app.dependency_overrides[get_cases] = lambda: real_cases
        yield TestClient(app)
        app.dependency_overrides.clear()

    def test_jan001_loads(self, real_client):
        resp = real_client.get("/api/v1/cases/JAN-001")
        assert resp.status_code == 200
        assert resp.json()["validation"]["sha256_valid"] is True
        assert resp.json()["validation"]["context_graph_valid"] is True

    def test_jan005_context_graph_critica(self, real_client):
        resp = real_client.get("/api/v1/cases/JAN-005")
        cg = resp.json()["context_graph"]
        assert cg["resource"]["sensitivity"] == "CRITICA"
        assert cg["urgency"]["real"] == "FABRICADA"

    def test_all_real_cases_valid(self, real_client):
        cases_dir = Path(__file__).parent.parent / "cases"
        import json as json_mod
        for fn in sorted(cases_dir.glob("JAN-*.json")):
            data = json_mod.loads(fn.read_text())
            case_id = data["case_id"]
            resp = real_client.get(f"/api/v1/cases/{case_id}")
            assert resp.status_code == 200, f"{case_id} returned {resp.status_code}"
            v = resp.json()["validation"]
            assert v["sha256_valid"], f"{case_id}: sha256_valid is False"
            assert v["context_graph_valid"], f"{case_id}: context_graph_valid is False"
            assert v["decision_tree_complete"], f"{case_id}: decision_tree_complete is False"
