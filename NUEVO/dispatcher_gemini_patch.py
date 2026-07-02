"""
PARCHE — dos cambios en app/core/dispatcher.py

1. Cambiar la línea de import al inicio:

  ANTES:
    from .backends import claude_backend, fallback_backend, ollama_backend

  DESPUÉS:
    from .backends import claude_backend, fallback_backend, gemini_backend, ollama_backend


2. Agregar el branch "gemini" dentro de generate_narrative(),
   ANTES del branch "ollama" (o después, el orden no importa):

  Insertar entre el cierre del bloque "claude" y el bloque "elif backend == 'ollama'":
"""

# ---------------------------------------------------------------------------
# Branch a insertar en generate_narrative() — después del bloque "claude"
# ---------------------------------------------------------------------------

        elif backend == "gemini":
            if not settings.gemini_api_key:
                logger.warning(
                    "LLM backend=gemini but JANUS_GEMINI_API_KEY is empty — using fallback"
                )
                return fallback_backend(system_prompt, user_prompt, context_es, context_en)

            model = getattr(settings, "gemini_model", "gemini-1.5-flash")
            return gemini_backend(
                system_prompt,
                user_prompt,
                context_es,
                context_en,
                api_key=settings.gemini_api_key,
                model=model,
            )
