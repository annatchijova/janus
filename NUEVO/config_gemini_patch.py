"""
PARCHE — una línea en app/config.py

Agregar DESPUÉS de la línea:
    gemini_api_key: str = ""

Agregar:
    gemini_model: str = "gemini-1.5-flash"

El modelo se puede sobreescribir en producción con:
    JANUS_GEMINI_MODEL=gemini-1.5-pro

Modelos disponibles (junio 2026):
    gemini-1.5-flash      — rápido, barato, bueno para narración
    gemini-1.5-pro        — más capaz, más caro
    gemini-2.0-flash-exp  — experimental, verificar disponibilidad en API
"""

# Línea a agregar:
gemini_model: str = "gemini-1.5-flash"
