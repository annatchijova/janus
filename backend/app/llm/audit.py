"""
Auditor post-LLM — contrato de reporte §4 (report/llm_contract.md).

El texto generado por el LLM se verifica ANTES de entregarse. Si viola
cualquier regla, el dispatcher descarta la narrativa y entrega el contexto
estructurado determinista (fail-closed: nunca bloquea el reporte, solo
degrada la prosa).

Reglas verificadas:
  1. Texto no vacío.
  2. Palabras prohibidas — match por límite de palabra con prefijo, para
     cubrir conjugaciones ("falló" dispara "fall..."? no: "fallaste" →
     \\bfallaste; "culpa" → \\bculpa cubre "culpables" pero no "disculpa").
     Los forbidden_words de los casos son palabras cortas ("mal", "bien"),
     por eso NO se usa substring: "normal" no debe disparar "mal".
  3. Números inventados — todo token numérico de la narrativa debe existir
     en el contexto determinista que se le entregó al LLM. El LLM narra
     cifras; no las crea.
  4. Comparaciones interpersonales ("mejor que", "peor que"...) — solo para
     reportes individuales. En reportes de cohorte comparar casos es
     legítimo, así que el chequeo es desactivable.
  5. Longitud máxima por sección.

El auditor es determinista y puro: sin I/O, sin LLM, sin estado.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Comparaciones interpersonales (contrato §4). Solo reportes individuales:
# el reporte nunca compara al participante con nadie.
_COMPARISON_PATTERNS: tuple[str, ...] = (
    r"\bmás\s+\w+\s+que\b", r"\bmás\s+que\b",
    r"\bmenos\s+\w+\s+que\b", r"\bmenos\s+que\b",
    r"\bmejor\s+que\b", r"\bpeor\s+que\b",
    r"\bbetter\s+than\b", r"\bworse\s+than\b",
    r"\bmore\s+\w+\s+than\b", r"\bmore\s+than\b",
    r"\bless\s+\w+\s+than\b", r"\bless\s+than\b",
    r"\bpromedio\s+de\s+los\s+dem[áa]s\b", r"\baverage\s+of\s+others\b",
)

# Token numérico: enteros o decimales con punto o coma, % opcional.
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")

DEFAULT_MAX_WORDS = 200


@dataclass(frozen=True)
class AuditResult:
    ok: bool
    violations: tuple[str, ...]


def _normalize_number(token: str) -> str:
    """'8,4' → '8.4'; '25.0' → '25'; '0.5820' → '0.582' (reformateos legítimos)."""
    t = token.replace(",", ".")
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t or "0"


def _numbers_in(text: str) -> set[str]:
    return {_normalize_number(m.group()) for m in _NUMBER_RE.finditer(text)}


def audit_narrative(
    text: str,
    *,
    allowed_source: str,
    forbidden_words: tuple[str, ...] = (),
    check_comparisons: bool = True,
    max_words: int = DEFAULT_MAX_WORDS,
) -> AuditResult:
    """
    Audita una narrativa generada por LLM contra su contexto determinista.

    allowed_source: concatenación de los contextos/emphasis entregados al LLM.
    Todo número de la narrativa debe existir ahí.
    """
    violations: list[str] = []

    stripped = text.strip()
    if not stripped:
        violations.append("empty_narrative")
        return AuditResult(ok=False, violations=tuple(violations))

    # 2. Palabras prohibidas — prefijo con límite de palabra, case-insensitive
    lowered = stripped.lower()
    for word in forbidden_words:
        w = word.strip().lower()
        if not w:
            continue
        if re.search(rf"\b{re.escape(w)}", lowered):
            violations.append(f"forbidden_word:{w}")

    # 3. Números inventados
    allowed_numbers = _numbers_in(allowed_source)
    for num in _numbers_in(stripped):
        if num not in allowed_numbers:
            violations.append(f"invented_number:{num}")

    # 4. Comparaciones interpersonales (solo reportes individuales)
    if check_comparisons:
        for pattern in _COMPARISON_PATTERNS:
            if re.search(pattern, lowered):
                violations.append(f"interpersonal_comparison:{pattern}")
                break

    # 5. Longitud
    if len(stripped.split()) > max_words:
        violations.append(f"too_long:>{max_words}_words")

    return AuditResult(ok=not violations, violations=tuple(violations))
