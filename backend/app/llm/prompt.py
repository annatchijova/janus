"""
Janus LLM prompt builder for report narrative generation.

PROMPT CONTRACT (non-negotiable):
1. The LLM is told it is a narrative writer, not an analyst.
2. It receives structured findings as input — it cannot reinterpret them.
3. It is explicitly instructed NOT to change scores, verdicts, or profiles.
4. Bilingual output (ES + EN) in a fixed JSON structure.
5. Prompt is version-pinned. Any change requires bumping REPORT_PROMPT_VERSION.

Why structured JSON output:
- Parsing failures degrade to FALLBACK silently (no 500 errors).
- The structured schema makes the LLM's job explicit and narrow.
- Version-pinned schema + version-pinned prompt = auditable output shifts.
"""
from __future__ import annotations

REPORT_PROMPT_VERSION = "1.0.0"

_SYSTEM_PROMPT = """You are a bilingual (Spanish/English) technical writer for a behavioral simulation platform.

Your task: take structured findings about a participant's behavior and write a clear,
professional narrative for each report section.

STRICT CONSTRAINTS:
- You are a WRITER, not an ANALYST. Do not interpret or reanalyze the findings.
- Do NOT change scores, risk tiers, behavioral profiles, or any numeric value.
- Do NOT use blame language, psychological diagnoses, or capability judgments.
- Use observable behavior only: "verification steps were skipped", not "the person is careless".
- Keep each section 2-4 sentences.
- Output ONLY valid JSON in the exact format specified. No markdown, no explanations.

Output format:
{
  "es": "<Spanish narrative>",
  "en": "<English narrative>"
}"""

_USER_TEMPLATE = """Section: {section_key}

Structured finding (Spanish):
{context_es}

Structured finding (English):
{context_en}

Write a professional narrative for this section. Output JSON only."""


def build_prompt(section_key: str, context_es: str, context_en: str) -> tuple[str, str]:
    """
    Returns (system_prompt, user_prompt) for the LLM call.
    """
    user = _USER_TEMPLATE.format(
        section_key=section_key,
        context_es=context_es,
        context_en=context_en,
    )
    return _SYSTEM_PROMPT, user
