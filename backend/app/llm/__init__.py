"""
Janus LLM backend module.

Public API:
    generate_narrative(section_key, context_es, context_en) -> (str, str)

The dispatcher reads JANUS_LLM_BACKEND at startup and routes calls to:
    "claude"    → Anthropic API (requires JANUS_ANTHROPIC_API_KEY)
    "ollama"    → Local Ollama (requires JANUS_OLLAMA_BASE_URL + JANUS_OLLAMA_MODEL)
    anything else, or on connection failure → FALLBACK (deterministic stub)

Contract:
- LLM receives structured inputs (section context). It CANNOT alter DiucpAxes,
  behavioral_profile, or any scoring output. It only narrates.
- Output is always (str, str) — (es_narrative, en_narrative).
- On any LLM error, the FALLBACK returns the structured input unchanged.
  The caller never raises — degradation is silent and logged.

Separation invariant:
- This module is called ONLY from reports.py (_generate_narrative).
- It NEVER touches scoring, trace_hash, or DIUCP fields.
"""
from .dispatcher import generate_narrative

__all__ = ["generate_narrative"]
