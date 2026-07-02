# Dockerfile — producción, Cloud Run
# Contexto de build: directorio backend/ (donde vive pyproject.toml)
#
# Build multi-stage:
#   builder — instala dependencias sin dev extras
#   runtime — imagen mínima, usuario no-root, puerto 8080

# ─── Stage 1: dependencias ──────────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

# Instalar sólo dependencias de producción
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir .

# ─── Stage 2: runtime ───────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

# Usuario no-root (requerido por Cloud Run best practices)
RUN useradd --create-home --shell /bin/bash janus
USER janus
WORKDIR /home/janus/app

# Copiar paquetes instalados desde builder
COPY --from=builder /usr/local/lib/python3.12/site-packages \
                    /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copiar código de la aplicación
COPY --chown=janus:janus . .

# Copiar casos (source of truth determinista — parte del imagen)
# En prod avanzada: montar desde Cloud Storage
COPY --chown=janus:janus ../cases /cases

# Cloud Run usa el puerto $PORT (default 8080)
ENV PORT=8080
EXPOSE 8080

# Health check — Cloud Run liveness probe
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"

# Entrada
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 2"]
