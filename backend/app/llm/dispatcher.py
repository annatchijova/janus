"""
LLM dispatcher — routes generate_narrative() calls to the configured backend.

Backend selection: JANUS_LLM_BACKEND env var (via settings).
    "claude"  → Anthropic API
    "ollama"  → local Ollama
    anything else → FALLBACK (deterministic, always works)

Degradation policy:
    If the selected backend fails (connection error, API error, parse error),
    the dispatcher catches the exception, logs a WARNING, and falls back to
    the deterministic stub. The report endpoint never raises due to LLM failure.

This is the ONLY place that reads settings.llm_backend.
Backends (backends.py) are pure functions — no settings import.
"""
from __future__ import annotations

import logging

from ..config import settings
from .backends import claude_backend, fallback_backend, ollama_backend
from .prompt import REPORT_PROMPT_VERSION, build_prompt

logger = logging.getLogger(__name__)

# Re-export version so reports.py can reference it
__all__ = ["generate_narrative", "REPORT_PROMPT_VERSION"]


def generate_narrative(
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...] = (),
    emphasis_es: str = "",
    emphasis_en: str = "",
) -> tuple[str, str]:
    """
    Generate a bilingual narrative for one report section.

    Returns (es_narrative, en_narrative).
    On LLM failure, returns (context_es, context_en) unchanged.
    Never raises — degradation is silent and logged.

    Called only from reports.py. Never touches scoring output.
    """
    system_prompt, user_prompt = build_prompt(
        section_key, context_es, context_en,
        forbidden_words=forbidden_words,
        emphasis_es=emphasis_es,
        emphasis_en=emphasis_en,
    )
    backend = settings.llm_backend.lower()

    try:
        if backend == "claude":
            if not settings.anthropic_api_key:
                logger.warning(
                    "LLM backend=claude but JANUS_ANTHROPIC_API_KEY is empty — using fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            model = getattr(settings, "anthropic_model", "claude-haiku-4-5-20251001")
            return claude_backend(
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                api_key=settings.anthropic_api_key,
                model=model,
            )

        elif backend == "ollama":
            if not settings.ollama_base_url:
                logger.warning(
                    "LLM backend=ollama but JANUS_OLLAMA_BASE_URL is empty — using fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            return ollama_backend(
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                base_url=settings.ollama_base_url,
                model=settings.ollama_model,
            )

        else:
            if backend not in ("fallback", "stub", ""):
                logger.info(
                    "LLM backend '%s' not recognized — using deterministic fallback", backend
                )
            return fallback_backend(system_prompt, user_prompt, context_es, context_en)

    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "LLM backend '%s' failed (%s: %s) — using deterministic fallback",
            backend,
            type(exc).__name__,
            exc,
        )
        return fallback_backend(system_prompt, user_prompt, context_es, context_en)
