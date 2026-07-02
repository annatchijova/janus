"""
Rate limiter compartido — instancia única usada en main.py y en los endpoints.

Separado de main.py para evitar imports circulares:
  main.py importa rate_limit → registra el limiter en app.state
  los endpoints importan rate_limit → usan @limiter.limit(...)

Storage: JANUS_RATELIMIT_STORAGE_URI (default memory://). El default es
POR INSTANCIA: en Cloud Run con N instancias, un límite de "10/minute" se
convierte en hasta 10×N por minuto y se resetea en cada deploy. Para límites
reales multi-instancia, apuntar a Redis/Memorystore:
    JANUS_RATELIMIT_STORAGE_URI=redis://<host>:6379
(la librería `limits` resuelve el backend por el esquema de la URI).
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

from .config import settings

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.ratelimit_storage_uri,
)
