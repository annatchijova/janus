"""
LLM dispatcher — versión async.

Cambios respecto al original:
  - generate_narrative pasa de def a async def
  - Gemini usa gemini_backend_async (nativo async, no bloquea event loop)
  - Claude y Ollama usan asyncio.to_thread (run sync en thread pool)
  - Fallback sigue siendo síncrono (instantáneo, sin I/O)

La interfaz pública no cambia: misma firma, mismo contrato de degradación.
__init__.py re-exporta generate_narrative sin cambios.

Backend selection: JANUS_LLM_BACKEND env var.
    "gemini"  → Google Gemini API (async nativo)
    "claude"  → Anthropic API (sync en thread pool)
    "ollama"  → local Ollama (sync en thread pool)
    cualquier otro → FALLBACK determinista

Degradation policy:
    Si el backend falla, retorna (context_es, context_en) sin modificar.
    El endpoint de reporte nunca levanta excepción por fallo de LLM.
"""
from __future__ import annotations

import asyncio
import logging

from ..config import settings
from .backends import (
    claude_backend,
    fallback_backend,
    gemini_backend_async,
    ollama_backend,
)
from .prompt import REPORT_PROMPT_VERSION, build_prompt

logger = logging.getLogger(__name__)

__all__ = ["generate_narrative", "REPORT_PROMPT_VERSION"]


async def generate_narrative(
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...] = (),
    emphasis_es: str = "",
    emphasis_en: str = "",
) -> tuple[str, str]:
    """
    Genera la narrativa bilingüe para una sección del reporte.

    Retorna (es_narrative, en_narrative).
    En cualquier fallo de LLM, retorna (context_es, context_en) sin modificar.
    Nunca levanta excepción — la degradación es silenciosa y logeada.

    Llamada desde reports.py. Nunca toca el output de scoring.
    """
    system_prompt, user_prompt = build_prompt(
        section_key, context_es, context_en,
        forbidden_words=forbidden_words,
        emphasis_es=emphasis_es,
        emphasis_en=emphasis_en,
    )
    backend = settings.llm_backend.lower()

    try:
        # ── Gemini — async nativo ────────────────────────────────────────────
        if backend == "gemini":
            if not settings.gemini_api_key:
                logger.warning(
                    "LLM backend=gemini pero JANUS_GEMINI_API_KEY está vacío — usando fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            model = getattr(settings, "gemini_model", "gemini-1.5-flash")
            return await gemini_backend_async(
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                api_key=settings.gemini_api_key,
                model=model,
            )

        # ── Claude — sync en thread pool ─────────────────────────────────────
        elif backend == "claude":
            if not settings.anthropic_api_key:
                logger.warning(
                    "LLM backend=claude pero JANUS_ANTHROPIC_API_KEY está vacío — usando fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            claude_model = getattr(settings, "anthropic_model", "claude-haiku-4-5-20251001")
            return await asyncio.to_thread(
                claude_backend,
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                api_key=settings.anthropic_api_key,
                model=claude_model,
            )

        # ── Ollama — sync en thread pool ─────────────────────────────────────
        elif backend == "ollama":
            if not settings.ollama_base_url:
                logger.warning(
                    "LLM backend=ollama pero JANUS_OLLAMA_BASE_URL está vacío — usando fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            return await asyncio.to_thread(
                ollama_backend,
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                base_url=settings.ollama_base_url,
                model=settings.ollama_model,
            )

        # ── Fallback determinista ────────────────────────────────────────────
        else:
            if backend not in ("fallback", "stub", ""):
                logger.info(
                    "LLM backend '%s' no reconocido — usando fallback determinista", backend
                )
            return fallback_backend(system_prompt, user_prompt, context_es, context_en)

    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "LLM backend '%s' falló (%s: %s) — usando fallback determinista",
            backend,
            type(exc).__name__,
            exc,
        )
        return fallback_backend(system_prompt, user_prompt, context_es, context_en)
