"""
Tests del export PDF del informe organizacional.

Contrato:
- render_org_report_html: escapa TODO texto (la narrativa viene de un LLM),
  respeta lang es/en, y maneja el caso de cohorte insuficiente
- render_org_report_pdf: produce un PDF real (magic %PDF)
- GET /assignments/{id}/org-report.pdf: 200, application/pdf, attachment
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app.core.pdf_render import (
    render_org_report_html,
    render_org_report_pdf,
)


def _fake_section(n: int) -> SimpleNamespace:
    return SimpleNamespace(
        title_es=f"Sección {n}",
        title_en=f"Section {n}",
        content_es=f"Contenido <b>es</b> {n}",
        content_en=f"Content <b>en</b> {n}",
    )


def _fake_report(**overrides) -> SimpleNamespace:
    metrics = SimpleNamespace(
        tokens_issued=20, tokens_redeemed=15, tokens_completed=12,
        sessions_scored=36,
        avg_diucp="0.7134", fall_rate="0.2500", verified_rate="0.5000",
        silence_gap_rate="0.0833",
        case_metrics=[SimpleNamespace(
            case_id="JAN-001", sessions_count=12, avg_diucp="0.7000",
            fall_rate="0.2500", pressure_vectors=["autoridad", "urgencia"],
        )],
    )
    r = SimpleNamespace(
        assignment_id=str(uuid.uuid4()),
        assignment_name="Q3 <script>alert(1)</script>",
        generated_at="2026-07-03T00:00:00+00:00",
        cohort_meets_minimum=True,
        cohort_min_size=5,
        metrics=metrics,
        narrative={"section_1": _fake_section(1), "section_2": _fake_section(2)},
        privacy_note="Sin datos individuales.",
    )
    for k, v in overrides.items():
        setattr(r, k, v)
    # El endpoint usa model_copy (Pydantic) para la privacy_note por idioma;
    # el fake lo emula sobre SimpleNamespace.
    r.model_copy = lambda update=None: SimpleNamespace(
        **{**{k: v for k, v in r.__dict__.items() if k != "model_copy"},
           **(update or {})}
    )
    return r


class TestHtmlRender:
    def test_escapa_html_de_narrativa_y_nombres(self):
        html_doc = render_org_report_html(_fake_report(), lang="es")
        # El <script> del nombre y el <b> de la narrativa quedan escapados
        assert "<script>" not in html_doc
        assert "&lt;script&gt;" in html_doc
        assert "<b>es</b>" not in html_doc
        assert "&lt;b&gt;es&lt;/b&gt;" in html_doc

    def test_lang_es_vs_en(self):
        es = render_org_report_html(_fake_report(), lang="es")
        en = render_org_report_html(_fake_report(), lang="en")
        assert "Informe Organizacional" in es and "Sección 1" in es
        assert "Organizational Resilience" in en and "Section 1" in en
        # El contenido narrativo también cambia de idioma
        assert "Contenido" in es and "Content" in en

    def test_lang_desconocido_cae_a_es(self):
        html_doc = render_org_report_html(_fake_report(), lang="xx")
        assert "Informe Organizacional" in html_doc

    def test_cohorte_insuficiente_sin_metricas(self):
        report = _fake_report(cohort_meets_minimum=False, metrics=None, narrative={})
        html_doc = render_org_report_html(report, lang="es")
        assert "no alcanza el mínimo" in html_doc
        assert "Métricas agregadas" not in html_doc


class TestPdfRender:
    def test_pdf_magic_bytes(self):
        pytest.importorskip("weasyprint")
        pdf = render_org_report_pdf(_fake_report(), lang="es")
        assert pdf[:5] == b"%PDF-"
        assert len(pdf) > 1000


class TestPdfEndpoint:
    def test_200_application_pdf(self, monkeypatch):
        pytest.importorskip("weasyprint")
        from backend.app.api.v1 import org_report as org_report_mod
        from backend.app.api.v1.org_report import get_cases
        from backend.app.db import get_db
        from backend.app.main import app
        from unittest.mock import AsyncMock

        report = _fake_report()

        async def fake_build(assignment_id, company, cases, db):
            return report

        monkeypatch.setattr(org_report_mod, "_build_org_report", fake_build)
        app.dependency_overrides[get_cases] = lambda: {}
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        try:
            c = TestClient(app)
            r = c.get(f"/api/v1/assignments/{report.assignment_id}/org-report.pdf?lang=en")
            assert r.status_code == 200, r.text
            assert r.headers["content-type"].startswith("application/pdf")
            assert "attachment" in r.headers["content-disposition"]
            assert r.content[:5] == b"%PDF-"
        finally:
            app.dependency_overrides.clear()

    def test_lang_invalido_422(self, monkeypatch):
        from backend.app.api.v1.org_report import get_cases
        from backend.app.db import get_db
        from backend.app.main import app
        from unittest.mock import AsyncMock

        app.dependency_overrides[get_cases] = lambda: {}
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        try:
            c = TestClient(app)
            r = c.get(f"/api/v1/assignments/{uuid.uuid4()}/org-report.pdf?lang=fr")
            assert r.status_code == 422
        finally:
            app.dependency_overrides.clear()
