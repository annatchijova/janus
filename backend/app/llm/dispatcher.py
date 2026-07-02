"""
LLM dispatcher — versión async con auditoría post-LLM y caché de narrativa.

Pipeline por sección (contrato report/llm_contract.md):
  1. Caché — mismo input estructurado → misma prosa, sin re-llamar al LLM
     (§6: efímero, en memoria, no persiste entre deploys).
  2. Backend — gemini (async nativo) | claude | ollama (thread pool).
  3. Auditoría (§4) — el texto generado se verifica contra el contexto:
     palabras prohibidas, números inventados, comparaciones interpersonales,
     longitud. Cualquier violación → se descarta la prosa y se entrega el
     contexto determinista (fail-closed, logeado).

Backend selection: JANUS_LLM_BACKEND env var.
    "gemini"  → Google Gemini API (async nativo)
    "claude"  → Anthropic API (sync en thread pool)
    "ollama"  → local Ollama (sync en thread pool)
    cualquier otro → FALLBACK determinista

Degradation policy:
    Si el backend falla, el JSON no parsea, o la auditoría rechaza el texto,
    retorna (context_es, context_en) sin modificar. El endpoint de reporte
    nunca levanta excepción por fallo de LLM.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import OrderedDict

from ..config import settings
from .audit import audit_narrative
from .backends import (
    claude_backend,
    fallback_backend,
    gemini_backend_async,
    ollama_backend,
)
from .prompt import REPORT_PROMPT_VERSION, build_prompt

logger = logging.getLogger(__name__)

__all__ = [
    "generate_narrative", "clear_narrative_cache",
    "get_llm_stats", "REPORT_PROMPT_VERSION",
]


# ---------------------------------------------------------------------------
# Observabilidad — contadores por proceso (efímeros, como el caché)
# ---------------------------------------------------------------------------

_stats: dict[str, int] = {
    "narratives_generated": 0,   # prosa LLM entregada (pasó auditoría)
    "cache_hits": 0,
    "audit_rejections": 0,       # secciones/idiomas degradados por el auditor
    "backend_errors": 0,         # excepciones del backend → fallback
    "fallbacks_served": 0,       # respuestas que terminaron en contexto sin LLM
}


def get_llm_stats() -> dict[str, int]:
    """Snapshot de contadores del pipeline de narrativa (por proceso)."""
    return dict(_stats)


# ---------------------------------------------------------------------------
# Caché de narrativa (§6) — LRU en memoria, efímero por proceso
# ---------------------------------------------------------------------------

_CACHE_MAX_ENTRIES = 512
_narrative_cache: OrderedDict[str, tuple[str, str]] = OrderedDict()


def _cache_key(
    backend: str,
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...],
    emphasis_es: str,
    emphasis_en: str,
    check_comparisons: bool,
) -> str:
    payload = json.dumps(
        [
            REPORT_PROMPT_VERSION, backend, section_key,
            context_es, context_en, list(forbidden_words),
            emphasis_es, emphasis_en, check_comparisons,
        ],
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def clear_narrative_cache() -> None:
    """Vacía el caché (tests y ops)."""
    _narrative_cache.clear()


def _cache_get(key: str) -> tuple[str, str] | None:
    cached = _narrative_cache.get(key)
    if cached is not None:
        _narrative_cache.move_to_end(key)
    return cached


def _cache_put(key: str, value: tuple[str, str]) -> None:
    _narrative_cache[key] = value
    _narrative_cache.move_to_end(key)
    while len(_narrative_cache) > _CACHE_MAX_ENTRIES:
        _narrative_cache.popitem(last=False)


# ---------------------------------------------------------------------------
# Backend call
# ---------------------------------------------------------------------------

async def _call_backend(
    backend: str,
    system_prompt: str,
    user_prompt: str,
    context_es: str,
    context_en: str,
) -> tuple[str, str]:
    """
    Despacha al backend configurado. Levanta en error de API — el caller
    captura y degrada. Backend sin credenciales → fallback directo.
    """
    if backend == "gemini":
        if not settings.gemini_api_key:
            logger.warning(
                "LLM backend=gemini pero JANUS_GEMINI_API_KEY está vacío — usando fallback"
            )
            return fallback_backend(system_prompt, user_prompt, context_es, context_en)
        model = getattr(settings, "gemini_model", "gemini-1.5-flash")
        return await gemini_backend_async(
            system_prompt, user_prompt, context_es, context_en,
            api_key=settings.gemini_api_key, model=model,
        )

    elif backend == "claude":
        if not settings.anthropic_api_key:
            logger.warning(
                "LLM backend=claude pero JANUS_ANTHROPIC_API_KEY está vacío — usando fallback"
            )
            return fallback_backend(system_prompt, user_prompt, context_es, context_en)
        claude_model = getattr(settings, "anthropic_model", "claude-haiku-4-5-20251001")
        return await asyncio.to_thread(
            claude_backend, system_prompt, user_prompt, context_es, context_en,
            api_key=settings.anthropic_api_key, model=claude_model,
        )

    elif backend == "ollama":
        if not settings.ollama_base_url:
            logger.warning(
                "LLM backend=ollama pero JANUS_OLLAMA_BASE_URL está vacío — usando fallback"
            )
            return fallback_backend(system_prompt, user_prompt, context_es, context_en)
        return await asyncio.to_thread(
            ollama_backend, system_prompt, user_prompt, context_es, context_en,
            base_url=settings.ollama_base_url, model=settings.ollama_model,
        )

    else:
        if backend not in ("fallback", "stub", ""):
            logger.info(
                "LLM backend '%s' no reconocido — usando fallback determinista", backend
            )
        return fallback_backend(system_prompt, user_prompt, context_es, context_en)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

async def generate_narrative(
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...] = (),
    emphasis_es: str = "",
    emphasis_en: str = "",
    check_comparisons: bool = True,
) -> tuple[str, str]:
    """
    Genera la narrativa bilingüe para una sección del reporte.

    Retorna (es_narrative, en_narrative).
    En cualquier fallo de LLM o rechazo del auditor, retorna
    (context_es, context_en) sin modificar. Nunca levanta excepción.

    check_comparisons: True para reportes individuales (prohibido comparar
    al participante); False para reportes de cohorte, donde comparar casos
    entre sí es legítimo.
    """
    backend = settings.llm_backend.lower()

    key = _cache_key(
        backend, section_key, context_es, context_en,
        forbidden_words, emphasis_es, emphasis_en, check_comparisons,
    )
    cached = _cache_get(key)
    if cached is not None:
        _stats["cache_hits"] += 1
        return cached

    system_prompt, user_prompt = build_prompt(
        section_key, context_es, context_en,
        forbidden_words=forbidden_words,
        emphasis_es=emphasis_es,
        emphasis_en=emphasis_en,
    )

    try:
        raw_es, raw_en = await _call_backend(
            backend, system_prompt, user_prompt, context_es, context_en
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "LLM backend '%s' falló (%s: %s) — usando fallback determinista",
            backend, type(exc).__name__, exc,
        )
        _stats["backend_errors"] += 1
        _stats["fallbacks_served"] += 1
        return context_es, context_en

    # Auditoría §4 — por idioma. Los números permitidos vienen de todo el
    # material entregado al LLM (ambos contextos + emphasis).
    allowed_source = " ".join((context_es, context_en, emphasis_es, emphasis_en))

    def _audited(raw: str, context: str, lang: str) -> str:
        if raw == context:
            return context  # ya es el fallback — nada que auditar
        result = audit_narrative(
            raw,
            allowed_source=allowed_source,
            forbidden_words=forbidden_words,
            check_comparisons=check_comparisons,
        )
        if result.ok:
            return raw
        logger.warning(
            "Auditoría de narrativa rechazó '%s' (%s): %s — usando contexto determinista",
            section_key, lang, ", ".join(result.violations),
        )
        _stats["audit_rejections"] += 1
        return context

    final_es = _audited(raw_es, context_es, "es")
    final_en = _audited(raw_en, context_en, "en")

    # Cachear solo narrativa real: los fallbacks no se cachean para que el
    # backend pueda recuperarse en el próximo request.
    if (final_es, final_en) != (context_es, context_en):
        _stats["narratives_generated"] += 1
        _cache_put(key, (final_es, final_en))
    else:
        _stats["fallbacks_served"] += 1

    return final_es, final_en
