# PATCH 1/3 — app/llm/backends.py
#
# Agregar esta función AL FINAL del archivo, después de ollama_backend.
# NO modificar nada más.
#
# Diferencia respecto a gemini_backend (sync):
#   Usa generate_content_async → no bloquea el event loop de asyncio.
#   Permite que asyncio.gather dispare N llamadas en paralelo.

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
