"""
PARCHE — agregar al final de app/core/backends.py
(después de ollama_backend)

Requiere: google-generativeai>=0.5.0 (ya en pyproject.toml)
"""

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
