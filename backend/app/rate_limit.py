"""
Rate limiter compartido — instancia única usada en main.py y en los endpoints.

Separado de main.py para evitar imports circulares:
  main.py importa rate_limit → registra el limiter en app.state
  los endpoints importan rate_limit → usan @limiter.limit(...)
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
