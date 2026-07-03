"""
Telemetría de producto — PostHog server-side, SIN PII.

Postura de privacidad (decisión de producto 2026-07):
  - SOLO eventos de negocio emitidos desde el backend. Nada de autocapture
    de frontend: el flujo del participante es anónimo por diseño y su
    comportamiento (hovers, decisiones, tiempos) es justamente el dato
    sensible que Janus protege.
  - distinct_id = "company:<uuid>" (el tenant) o "system". Jamás un user_id,
    token, email o nombre.
  - Las propiedades permitidas son contadores y categorías (case_id, tier,
    counts). Nunca contenido de sesión, scores individuales atribuibles,
    ni identidad.

Operación:
  - Sin JANUS_POSTHOG_KEY: no-op total (cero red, cero dependencia activa).
  - Fail-open: un error de telemetría NUNCA rompe el request — se loguea
    en debug y se sigue.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from .config import settings

logger = logging.getLogger(__name__)

_client: Any = None
_client_init_attempted = False


def _get_client():
    """Cliente PostHog lazy. None si no hay key o la librería falla."""
    global _client, _client_init_attempted
    if _client_init_attempted:
        return _client
    _client_init_attempted = True
    if not settings.posthog_key:
        return None
    try:
        from posthog import Posthog
        _client = Posthog(settings.posthog_key, host=settings.posthog_host)
    except Exception:  # pylint: disable=broad-except
        logger.debug("PostHog init failed — telemetry disabled", exc_info=True)
        _client = None
    return _client


def track(
    event: str,
    *,
    company_id: uuid.UUID | None = None,
    properties: dict[str, Any] | None = None,
) -> None:
    """
    Emite un evento de negocio. No-op sin key configurada; fail-open siempre.

    company_id es el ÚNICO identificador permitido (es el tenant, no una
    persona). properties debe contener solo categorías/contadores — el
    caller es responsable de no pasar PII; esta capa no la conoce.
    """
    client = _get_client()
    if client is None:
        return
    try:
        distinct_id = f"company:{company_id}" if company_id else "system"
        client.capture(
            distinct_id=distinct_id,
            event=event,
            properties=properties or {},
        )
    except Exception:  # pylint: disable=broad-except
        logger.debug("PostHog capture failed for %s — ignored", event, exc_info=True)


def reset_for_tests() -> None:
    """Resetea el estado lazy (solo tests)."""
    global _client, _client_init_attempted
    _client = None
    _client_init_attempted = False
