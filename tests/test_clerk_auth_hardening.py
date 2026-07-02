"""
Tests del hardening opcional del JWT de Clerk (P2 de SECURITY_REVIEW.md).

Contrato:
- JANUS_CLERK_ISSUER vacío  → no se valida iss (compat: nada cambia).
- JANUS_CLERK_ISSUER seteado → PyJWT valida iss (fail-closed); mismatch → 401.
- JANUS_CLERK_AUTHORIZED_PARTIES vacío → no se valida azp.
- JANUS_CLERK_AUTHORIZED_PARTIES seteado → azp fuera de la lista → 401.

Los tests interceptan jwt.decode para capturar los kwargs efectivos — la
verificación criptográfica real es de PyJWT; acá se verifica NUESTRO cableado.
"""
from __future__ import annotations

from types import SimpleNamespace

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from backend.app.api.v1 import clerk_auth
from backend.app.config import settings


ISSUER = "https://janus-test.clerk.accounts.dev"
FRONTEND = "https://app.janus-test.com"


@pytest.fixture
def fake_jwks(monkeypatch):
    """JWKS client dummy — la firma no se verifica en estos tests."""
    monkeypatch.setattr(
        clerk_auth, "_get_jwks_client",
        lambda: SimpleNamespace(
            get_signing_key_from_jwt=lambda tok: SimpleNamespace(key="test-key")
        ),
    )


def _capture_decode(monkeypatch, payload=None, raises=None):
    """Reemplaza jwt.decode capturando args; retorna el dict de captura."""
    captured: dict = {}

    def fake_decode(token, key, **kwargs):
        captured.update(kwargs)
        if raises is not None:
            raise raises
        return dict(payload or {"sub": "user_1"})

    monkeypatch.setattr(clerk_auth.jwt, "decode", fake_decode)
    return captured


class TestIssuerValidation:
    def test_sin_issuer_configurado_no_se_valida(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_issuer", "")
        captured = _capture_decode(monkeypatch)
        clerk_auth._verify_jwt("Bearer x")
        assert captured["options"]["verify_iss"] is False
        assert "issuer" not in captured

    def test_issuer_configurado_se_pasa_a_pyjwt(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_issuer", ISSUER)
        captured = _capture_decode(monkeypatch)
        clerk_auth._verify_jwt("Bearer x")
        assert captured["options"]["verify_iss"] is True
        assert captured["issuer"] == ISSUER

    def test_issuer_mismatch_401(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_issuer", ISSUER)
        _capture_decode(monkeypatch, raises=pyjwt.InvalidIssuerError("iss mismatch"))
        with pytest.raises(HTTPException) as exc:
            clerk_auth._verify_jwt("Bearer x")
        assert exc.value.status_code == 401


class TestAzpValidation:
    def test_sin_lista_no_se_valida_azp(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_authorized_parties", [])
        _capture_decode(monkeypatch, payload={"sub": "u", "azp": "https://cualquiera"})
        payload = clerk_auth._verify_jwt("Bearer x")
        assert payload["sub"] == "u"

    def test_azp_autorizado_pasa(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_authorized_parties", [FRONTEND])
        _capture_decode(monkeypatch, payload={"sub": "u", "azp": FRONTEND})
        payload = clerk_auth._verify_jwt("Bearer x")
        assert payload["azp"] == FRONTEND

    def test_azp_no_autorizado_401(self, fake_jwks, monkeypatch):
        monkeypatch.setattr(settings, "clerk_authorized_parties", [FRONTEND])
        _capture_decode(monkeypatch, payload={"sub": "u", "azp": "https://otra-app.evil"})
        with pytest.raises(HTTPException) as exc:
            clerk_auth._verify_jwt("Bearer x")
        assert exc.value.status_code == 401

    def test_azp_ausente_con_lista_configurada_401(self, fake_jwks, monkeypatch):
        # Token sin claim azp cuando la lista está configurada → fail-closed.
        monkeypatch.setattr(settings, "clerk_authorized_parties", [FRONTEND])
        _capture_decode(monkeypatch, payload={"sub": "u"})
        with pytest.raises(HTTPException) as exc:
            clerk_auth._verify_jwt("Bearer x")
        assert exc.value.status_code == 401
