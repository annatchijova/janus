"""
LLM backend implementations.

Each backend is a callable:
    backend(system: str, user: str) -> tuple[str, str]  # (es, en)

On any error, backends raise. The dispatcher catches and falls back.

Backends:
- claude_backend: Anthropic API (claude-3-5-haiku-20241022 for cost-efficiency)
- ollama_backend: local Ollama via HTTP
- fallback_backend: returns structured input unchanged (deterministic, always works)
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# JSON parser (shared) — extracts {es, en} from LLM output
# ---------------------------------------------------------------------------

def _parse_json_output(raw: str, context_es: str, context_en: str) -> tuple[str, str]:
    """
    Parse LLM JSON output. On failure, returns (context_es, context_en) unchanged.
    Accepts raw JSON or JSON embedded in markdown code blocks.
    """
    text = raw.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(
            line for line in lines
            if not line.startswith("```")
        ).strip()
    try:
        data = json.loads(text)
        es = str(data.get("es") or context_es)
        en = str(data.get("en") or context_en)
        return es, en
    except (json.JSONDecodeError, KeyError, TypeError):
        logger.warning("LLM output could not be parsed as JSON — falling back to structured input")
        return context_es, context_en


# ---------------------------------------------------------------------------
# Fallback — deterministic, always works
# ---------------------------------------------------------------------------

def fallback_backend(
    system: str,  # noqa: ARG001
    user: str,    # noqa: ARG001
    context_es: str,
    context_en: str,
) -> tuple[str, str]:
    """
    Deterministic fallback — returns structured input as-is.
    Used when no LLM backend is configured or on connection failure.
    """
    return context_es, context_en


# ---------------------------------------------------------------------------
# Anthropic (Claude) backend
# ---------------------------------------------------------------------------

def claude_backend(
    system: str,
    user: str,
    context_es: str,
    context_en: str,
    *,
    api_key: str,
    model: str = "claude-haiku-4-5-20251001",
) -> tuple[str, str]:
    """
    Call Anthropic API synchronously.

    Uses claude-haiku-4-5-20251001 by default (cost-efficient for narrative generation).
    Override with JANUS_ANTHROPIC_MODEL env var if needed.

    Raises on any API error — caller catches and falls back.
    """
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("anthropic package not installed")

    client = anthropic.Anthropic(api_key=api_key)
    message = client.messages.create(
        model=model,
        max_tokens=512,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    raw = message.content[0].text if message.content else ""
    return _parse_json_output(raw, context_es, context_en)


# ---------------------------------------------------------------------------
# Ollama backend
# ---------------------------------------------------------------------------

def ollama_backend(
    system: str,
    user: str,
    context_es: str,
    context_en: str,
    *,
    base_url: str,
    model: str,
) -> tuple[str, str]:
    """
    Call local Ollama via HTTP (sync).

    Raises on connection error or non-200 status — caller catches and falls back.
    """
    try:
        import httpx
    except ImportError:
        raise RuntimeError("httpx package not installed")

    prompt = f"{system}\n\n{user}"
    response = httpx.post(
        f"{base_url.rstrip('/')}/api/generate",
        json={"model": model, "prompt": prompt, "stream": False},
        timeout=30.0,
    )
    response.raise_for_status()
    raw = response.json().get("response", "")
    return _parse_json_output(raw, context_es, context_en)


# ---------------------------------------------------------------------------
# Gemini backend
# ---------------------------------------------------------------------------

def gemini_backend(
    system: str,
    user: str,
    context_es: str,
    context_en: str,
    *,
    api_key: str,
    model: str = "gemini-1.5-flash",
) -> tuple[str, str]:
    """
    Call Google Gemini via google-generativeai SDK (sync).

    Uses gemini-1.5-flash by default: cost-efficient and fast enough
    for narrative generation. Override with JANUS_GEMINI_MODEL env var.

    Raises on any API error — caller (dispatcher) catches and falls back.

    NOTE: the LLM only narrates. All scoring decisions were made before
    this call. This function never touches decision_path or DIUCP scores.
    """
    try:
        import google.generativeai as genai
    except ImportError:
        raise RuntimeError("google-generativeai package not installed")

    genai.configure(api_key=api_key)

    genai_model = genai.GenerativeModel(
        model_name=model,
        system_instruction=system,
    )

    response = genai_model.generate_content(user)
    raw: str = response.text or ""

    return _parse_json_output(raw, context_es, context_en)


async def gemini_backend_async(
    system: str,
    user: str,
    context_es: str,
    context_en: str,
    *,
    api_key: str,
    model: str = "gemini-1.5-flash",
) -> tuple[str, str]:
    """
    Gemini via google-generativeai SDK — versión async nativa.

    Usa model.generate_content_async() para no bloquear el event loop.
    Llamada desde dispatcher.generate_narrative (async).

    El LLM solo narra. No toca scoring, DIUCP, ni decision_path.
    Raises en error de API — el dispatcher captura y hace fallback.
    """
    try:
        import google.generativeai as genai
    except ImportError:
        raise RuntimeError("google-generativeai package not installed")

    genai.configure(api_key=api_key)

    genai_model = genai.GenerativeModel(
        model_name=model,
        system_instruction=system,
    )

    response = await genai_model.generate_content_async(user)
    raw: str = response.text or ""

    return _parse_json_output(raw, context_es, context_en)
