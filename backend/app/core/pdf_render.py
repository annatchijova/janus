"""
Render server-side del informe organizacional a PDF (WeasyPrint).

Decisión de producto (2026-07): el deliverable que un HR adjunta/imprime debe
ser idéntico para todos — render en el backend desde HTML+CSS, no print CSS
del navegador.

Separación:
  - render_org_report_html(report, lang): puro, sin dependencias — testeable
    siempre. TODO el texto pasa por html.escape (la narrativa viene de un LLM;
    jamás se inyecta HTML sin escapar).
  - render_org_report_pdf(report, lang): import lazy de weasyprint. Si la
    librería (o sus dependencias de sistema: Pango) no están, levanta
    PdfRenderUnavailable — el endpoint lo traduce a 501 con instrucción clara.

i18n: lang "es"|"en". Las secciones narrativas ya son bilingües
(ReportSection.title_es/en, content_es/en); las etiquetas fijas del template
viven en _LABELS.
"""
from __future__ import annotations

import html
from typing import Any

_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "title": "Informe Organizacional de Resiliencia",
        "assignment": "Assignment",
        "generated": "Generado",
        "participation": "Participación",
        "tokens_issued": "Tokens emitidos",
        "tokens_redeemed": "Tokens canjeados",
        "tokens_completed": "Tokens completados",
        "sessions_scored": "Sesiones evaluadas",
        "aggregates": "Métricas agregadas",
        "avg_diucp": "DIUCP promedio",
        "fall_rate": "Tasa de caída",
        "verified_rate": "Tasa de verificación",
        "silence_gap_rate": "Tasa de brecha de silencio",
        "per_case": "Métricas por caso",
        "case": "Caso",
        "sessions": "Sesiones",
        "pressure_vectors": "Vectores de presión",
        "narrative": "Análisis narrado",
        "cohort_small": (
            "La cohorte no alcanza el mínimo requerido para reportar métricas "
            "agregadas. Solo se muestra participación."
        ),
        "privacy": "Nota de privacidad",
    },
    "en": {
        "title": "Organizational Resilience Report",
        "assignment": "Assignment",
        "generated": "Generated",
        "participation": "Participation",
        "tokens_issued": "Tokens issued",
        "tokens_redeemed": "Tokens redeemed",
        "tokens_completed": "Tokens completed",
        "sessions_scored": "Sessions scored",
        "aggregates": "Aggregate metrics",
        "avg_diucp": "Average DIUCP",
        "fall_rate": "Fall rate",
        "verified_rate": "Verification rate",
        "silence_gap_rate": "Silence gap rate",
        "per_case": "Per-case metrics",
        "case": "Case",
        "sessions": "Sessions",
        "pressure_vectors": "Pressure vectors",
        "narrative": "Narrative analysis",
        "cohort_small": (
            "The cohort does not meet the minimum required to report aggregate "
            "metrics. Only participation is shown."
        ),
        "privacy": "Privacy note",
    },
}

_CSS = """
@page { size: A4; margin: 2.2cm 1.8cm; }
body  { font-family: Helvetica, Arial, sans-serif; color: #1a1a1a;
        font-size: 10.5pt; line-height: 1.45; }
h1    { font-size: 19pt; margin: 0 0 2pt 0; }
h2    { font-size: 13pt; margin: 18pt 0 6pt 0; border-bottom: 1.5pt solid #1a1a1a;
        padding-bottom: 2pt; }
h3    { font-size: 11pt; margin: 12pt 0 4pt 0; }
.meta { color: #555; font-size: 9pt; margin-bottom: 14pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; }
th,td { border: 0.5pt solid #999; padding: 3.5pt 6pt; text-align: left;
        font-size: 9.5pt; }
th    { background: #efefef; }
.privacy { margin-top: 20pt; padding: 8pt; background: #f5f5f5;
           font-size: 8.5pt; color: #444; }
.section-content { white-space: pre-wrap; }
"""


class PdfRenderUnavailable(RuntimeError):
    """WeasyPrint (o sus librerías de sistema) no está disponible."""


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def render_org_report_html(report: Any, lang: str = "es") -> str:
    """
    HTML auto-contenido del informe. `report` es un OrgReportResponse
    (o cualquier objeto con esos atributos). Puro — sin I/O.
    """
    lang = lang if lang in _LABELS else "es"
    L = _LABELS[lang]

    parts: list[str] = [
        f"<style>{_CSS}</style>",
        f"<h1>{_e(L['title'])}</h1>",
        f"<div class='meta'>{_e(L['assignment'])}: <b>{_e(report.assignment_name)}</b>"
        f" · {_e(L['generated'])}: {_e(report.generated_at)}"
        f" · ID: {_e(report.assignment_id)}</div>",
    ]

    m = report.metrics
    if getattr(report, "privacy_hold", False):
        parts.append(f"<p><i>{_e(report.privacy_hold_reason or L['cohort_small'])}</i></p>")
    elif not report.cohort_meets_minimum or m is None:
        parts.append(f"<p><i>{_e(L['cohort_small'])}</i></p>")
    else:
        parts.append(f"<h2>{_e(L['participation'])}</h2><table>")
        for label_key, value in (
            ("tokens_issued", m.tokens_issued),
            ("tokens_redeemed", m.tokens_redeemed),
            ("tokens_completed", m.tokens_completed),
            ("sessions_scored", m.sessions_scored),
        ):
            parts.append(f"<tr><th>{_e(L[label_key])}</th><td>{_e(value)}</td></tr>")
        parts.append("</table>")

        parts.append(f"<h2>{_e(L['aggregates'])}</h2><table>")
        for label_key, value in (
            ("avg_diucp", m.avg_diucp),
            ("fall_rate", m.fall_rate),
            ("verified_rate", m.verified_rate),
            ("silence_gap_rate", m.silence_gap_rate),
        ):
            parts.append(f"<tr><th>{_e(L[label_key])}</th><td>{_e(value)}</td></tr>")
        parts.append("</table>")

        if m.case_metrics:
            parts.append(f"<h2>{_e(L['per_case'])}</h2><table>")
            parts.append(
                f"<tr><th>{_e(L['case'])}</th><th>{_e(L['sessions'])}</th>"
                f"<th>{_e(L['avg_diucp'])}</th><th>{_e(L['fall_rate'])}</th>"
                f"<th>{_e(L['pressure_vectors'])}</th></tr>"
            )
            for c in m.case_metrics:
                vectors = ", ".join(c.pressure_vectors) if c.pressure_vectors else "—"
                parts.append(
                    f"<tr><td>{_e(c.case_id)}</td><td>{_e(c.sessions_count)}</td>"
                    f"<td>{_e(c.avg_diucp)}</td><td>{_e(c.fall_rate)}</td>"
                    f"<td>{_e(vectors)}</td></tr>"
                )
            parts.append("</table>")

    if report.narrative:
        parts.append(f"<h2>{_e(L['narrative'])}</h2>")
        for key in sorted(report.narrative.keys()):
            section = report.narrative[key]
            title = section.title_es if lang == "es" else section.title_en
            content = section.content_es if lang == "es" else section.content_en
            parts.append(f"<h3>{_e(title)}</h3>")
            parts.append(f"<div class='section-content'>{_e(content)}</div>")

    parts.append(
        f"<div class='privacy'><b>{_e(L['privacy'])}:</b> {_e(report.privacy_note)}</div>"
    )
    return "\n".join(parts)


def render_org_report_pdf(report: Any, lang: str = "es") -> bytes:
    """HTML → PDF. Levanta PdfRenderUnavailable si WeasyPrint no está."""
    try:
        from weasyprint import HTML  # import lazy: dependencia pesada
    except Exception as exc:  # pylint: disable=broad-except
        raise PdfRenderUnavailable(
            "WeasyPrint no está disponible. Instalar `weasyprint` y las "
            "librerías de sistema (libpango-1.0-0, libpangoft2-1.0-0) — "
            "ver backend/Dockerfile."
        ) from exc
    html_doc = render_org_report_html(report, lang=lang)
    return HTML(string=html_doc).write_pdf()
