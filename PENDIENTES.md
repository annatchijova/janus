# Pendientes — Janus

Estado al 2026-07-02 (revisado tras la pasada de seguridad + determinismo de la
rama `claude/janus-hash-chain-verify-j7notm`). Detalle técnico de los hallazgos
H1–H5, C1 y D1–D4 en `SECURITY_REVIEW.md`.

---

## Hecho desde la última auditoría

### Tanda anterior (commits en main)

- **Reporte organizacional narrado** — `GET /assignments/{id}/org-report`: métricas
  extendidas de cohorte + 5 secciones narradas (Gemini), guardia de cohorte,
  framing proceso-no-personas. Panel en HRDashboard con copia y descarga .md.
- **Auditor post-LLM** (`llm/audit.py`, contrato §4) y **caché de narrativa**
  (dispatcher, contrato §6). Contadores de observabilidad en `/health`.
- **Hash chain tamper-evident**: `audit_events` (cadena por empresa) y
  `event_audit_logs` (cadena por sesión). Verificación en `GET /audit/integrity`.
  Migración `a9c1d3e5f7b2` con backfill.
- **Gemini como backend por defecto** (`JANUS_LLM_BACKEND`); migración futura a
  Claude = cambiar env var.
- **CI en GitHub Actions** (pytest + tsc + vite build) y `pyproject` con
  build-backend válido (`pip install -e ".[dev]"` funciona).
- **Flujo demo arreglado**: la demo renderiza el resultado del scoring desde el
  propio POST /sessions (DemoResultView); ReportView es presentación pura y el
  flujo de participante ya no hace doble fetch al endpoint equivocado.
- **Rate limits** en los endpoints con LLM (org-report, reports, sim_report).
- **Tendencias**: `GET /insights/trends` + TrendPanel — evolución de tasas entre
  assignments sucesivos de la empresa.
- P1.4/P1.5/P1.6/P1.7 y los P2 de la tanda anterior (state machine, pesos DIUCP,
  report_generated_at, wiring report-policy, tests directory-wide).

### Esta tanda (rama `claude/janus-hash-chain-verify-j7notm`, pendiente de merge)

- **Hash chain — endurecimiento (paridad con VIGÍA)**: (1) anclaje HMAC keyed
  opcional (`entry_hmac = HMAC-SHA256(JANUS_HMAC_KEY, entry_hash)`; columna +
  migración `b7d4f2a9c1e8`) — sin clave, la cadena SHA-256 pura es recomputable
  por un atacante con acceso de escritura a la DB; con clave, no. (2) Verificador
  externo standalone stdlib-only (`scripts/verify_audit_chain.py` + `GET
  /audit/export`) — verificación independiente del backend. (3) `verify_chain`
  acumula TODOS los eslabones inválidos (antes se detenía en el primero);
  expuesto en `GET /audit/integrity` (`errors[]`).
  Config: `export JANUS_HMAC_KEY=<hex>` (o `JANUS_HMAC_KEY_FILE=<ruta>`).
- **Revisión de seguridad (H1–H5 + C1, ver SECURITY_REVIEW.md)**: aislamiento
  multi-tenant reparado (`company_id` nunca se escribía; migración de backfill
  `c8e5a3b1d9f4`), demo `POST /sessions` estrictamente anónimo (fuga cross-user
  + replay de Idempotency-Key cerrados), `previous_seats` en el audit de Stripe,
  docstring IDOR en users.py, replay reproducible para eventos fuera de orden
  (`normalize_batch` ordena por `offset_ms` como la creación), y
  `--proxy-headers` en el Dockerfile para rate limiting real detrás de Cloud Run.
- **Determinismo del core, pasada 2 (D1–D4, ver SECURITY_REVIEW.md)**: ventana
  de `behavioral_consistency` determinista (desempate por `id` en las 4 queries),
  ventana del perfil idéntica a la de creación con filas legacy `diucp` NULL,
  `compute_behavioral_consistency` inmune al contexto Decimal global
  (`localcontext(prec=28)` en toda la computación), y API muerta retirada de
  `calibration.weight_sensitivity`. `context_graph.py` y `noise_model.py`
  revisados: limpios.
- **Escala + hardening (E1–E5 + P2, ver SECURITY_REVIEW.md)**: rate limiter con
  storage configurable (Redis para multi-instancia), pool de DB con
  pre-ping/recycle/dimensionable, paginación estable en `GET /sessions`,
  índices compuestos para los hot paths (migración `d9f6b4a2c7e0`),
  `GET /audit/export` paginado (verificador externo acepta segmentos), y
  validación opt-in de `iss`/`azp` en el JWT de Clerk
  (`JANUS_CLERK_ISSUER`/`JANUS_CLERK_AUTHORIZED_PARTIES`).
- Suite: **700 passed**.

---

## 1. Acción requerida (P0, no bloqueante)

### 1a. Mergear la rama `claude/janus-hash-chain-verify-j7notm`

Todo lo de "esta tanda" vive ahí. CI corre pytest + tsc + build.

### 1b. DB dev sin `alembic_version`

El esquema dev se construyó a mano; las migraciones ya están consolidadas.
**Ojo:** `upgrade head` ahora aplica CUATRO migraciones nuevas, no una:
`a9c1d3e5f7b2` (hash chain + backfill) → `b7d4f2a9c1e8` (entry_hmac) →
`c8e5a3b1d9f4` (backfill de company_id) → `d9f6b4a2c7e0` (índices compuestos).

**Acción (elegir una):**

```bash
# a) conservar datos actuales: marcar la base como migrada hasta la revisión
#    previa al hash chain y aplicar solo las nuevas
alembic stamp f1a3b5c9d02e
alembic upgrade head          # a9c1d3e5f7b2 + b7d4f2a9c1e8 + c8e5a3b1d9f4 + d9f6b4a2c7e0

# b) rebuild limpio (descarta datos dev)
alembic upgrade head
```

Nota: el backfill de `company_id` (`c8e5a3b1d9f4`) solo toca filas con
`company_id IS NULL`; el del hash chain (`a9c1d3e5f7b2`) recomputa la cadena
completa de forma determinista. Alembic garantiza aplicación única en ambos
casos.

### 1c. Setear `JANUS_HMAC_KEY` en producción

Sin la clave, `entry_hmac` no se emite y la cadena queda solo-SHA-256
(recomputable por un atacante con escritura en la DB). Generar:
`python3 -c "import secrets; print(secrets.token_hex(32))"` y exportar
`JANUS_HMAC_KEY` (o `JANUS_HMAC_KEY_FILE`) en el entorno de Cloud Run.

### 1d. Config de producción para escala (nuevas env vars, todas opt-in)

```bash
# Rate limiting real con >1 instancia de Cloud Run (default: memory://,
# que multiplica los límites por N instancias):
JANUS_RATELIMIT_STORAGE_URI=redis://<memorystore-host>:6379

# Hardening JWT (activar con los valores del tenant de Clerk):
JANUS_CLERK_ISSUER=https://<frontend-api>.clerk.accounts.dev
JANUS_CLERK_AUTHORIZED_PARTIES=["https://app.<dominio>"]

# Pool de DB (defaults: 10/20/1800; regla: pool_size × max_instances
# < max_connections de Cloud SQL):
JANUS_DB_POOL_SIZE=10
JANUS_DB_MAX_OVERFLOW=20
JANUS_DB_POOL_RECYCLE=1800
```

---

## 2. Decisiones de producto pendientes (P1/P2 de SECURITY_REVIEW.md)

- **P1 · Historial de usuario autenticado**: el demo `POST /sessions` quedó
  estrictamente anónimo (fix H2). Si se quiere que usuarios autenticados
  construyan historial para `behavioral_consistency`, hace falta un endpoint
  CON auth Clerk que use la identidad del JWT — nunca un `user_id` del body en
  un endpoint sin auth. Decidir si el producto lo necesita.
- **P2 · Validación de `iss`/`azp` en el JWT de Clerk**: defensa en profundidad,
  hoy redundante (clave pineada al JWKS de un único Clerk). Recomendable solo
  si en el futuro se aceptan tokens de más de un emisor.

---

## 3. Diferido (P2 — calidad, no urgente) — sin cambios

- **i18n del frontend**: HRDashboard y paneles nuevos están hardcodeados en ES
  (el flujo de participante sí usa i18n). Los directorios `backend/app/i18n/es|en`
  siguen vacíos (solo `__init__.py`).
- **Dedup de flujos de creación de sesión** (`sessions.py` vs `sim_sessions.py`,
  ~250 líneas) — **excluido explícitamente** en la tanda anterior; mantener la
  decisión salvo cambio de criterio. Son dos identidades distintas (user_id vs
  token) con CHECK constraint XOR. Nota: la lógica compartida nueva ya se
  extrajo a `event_processing.py`; el dedup restante es el cuerpo del endpoint.
- **Export PDF** del informe organizacional (hoy: Markdown descargable).
- **Telemetría producto** (posthog está en config/dependencias, sin eventos
  emitidos).
