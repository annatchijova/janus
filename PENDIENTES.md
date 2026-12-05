# Pendientes — Janus

Current branch and work review: [2026-12-05 work review](docs/WORK_REVIEW_2026-12-05.md).
The inventory below is a historical July snapshot; use the current review for open measurement and case-definition work.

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

### Esta tanda (rama `claude/janus-hash-chain-verify-j7notm`, mergeada a `main` el 2026-07-17 vía PR #2)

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

### 1a. ~~Mergear la rama `claude/janus-hash-chain-verify-j7notm`~~ — HECHO

Mergeada a `main` el 2026-07-17 (PR #2). Después entró PR #3
(`claude/ui-ux-improvements-seyeup`, i18n del dashboard admin) — también
en `main`. `main` está al día con `origin/main`.

### 1b. ~~DB dev sin `alembic_version`~~ — HECHO (2026-07-23)

El diagnóstico original ya no aplicaba: `alembic_version` SÍ existía (en
`c5e2b9f31f42`), pero el esquema real ya tenía las columnas/backfills de
CASI todas las migraciones hasta `c8e5a3b1d9f4` inclusive (alguien corrió
las migraciones contra la DB sin que el stamp se actualizara en paso —
verificado columna por columna antes de tocar nada, no asumido). Solo
faltaba de verdad la última: los índices compuestos de `d9f6b4a2c7e0`.

Acción tomada: `alembic stamp c8e5a3b1d9f4` (reflejar el estado real
verificado, sin re-ejecutar DDL ya aplicado) → `alembic upgrade head`
(aplicó únicamente los dos índices faltantes,
`ix_sim_sessions_company_started` / `ix_sim_sessions_user_started`).
Verificado: `alembic_version = d9f6b4a2c7e0`, ambos índices presentes,
suite completa **716 passed, 2 skipped** contra la DB migrada.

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

## 2. Decisiones de producto — RESUELTAS (2026-07)

- **P1 · Historial autenticado**: ✅ implementado — `POST /api/v1/me/sessions`
  (identidad del JWT, jamás del body; ver SECURITY_REVIEW.md).
- **P2 · `iss`/`azp`**: ✅ implementado opt-in
  (`JANUS_CLERK_ISSUER`/`JANUS_CLERK_AUTHORIZED_PARTIES`).
- **PDF**: ✅ server-side WeasyPrint — `GET /assignments/{id}/org-report.pdf?lang=es|en`
  (Dockerfile con libpango; sin la lib → 501, no rompe el boot).
- **Telemetría**: ✅ PostHog server-side sin PII (`backend/app/telemetry.py`,
  no-op sin `JANUS_POSTHOG_KEY`; distinct_id = tenant, nunca persona; sin
  autocapture de frontend por el pilar de anonimato).
- **i18n**: decisión ES + EN. Backend: las secciones narrativas ya son
  bilingües y el PDF acepta `?lang`. Frontend: dashboard extraído a
  `useI18n()` (esta rama).

---

## 3. Diferido (P2 — calidad, no urgente)

- **Dedup de flujos de creación de sesión** (`sessions.py` vs `sim_sessions.py`
  vs `me_sessions.py`) — **excluido explícitamente**; mantener la decisión
  salvo cambio de criterio. Son identidades distintas (user_id vs token) con
  CHECK constraint XOR. La lógica compartida ya vive en `event_processing.py`.
- **i18n backend de reportes individuales** (sim_report): el org-report ya es
  bilingüe; el reporte individual narrado sigue ES-only.
