# Pendientes — Janus

Estado al 2026-07-02. (Histórico de la auditoría del 2026-06-26 abajo, ya resuelto en su mayoría.)

---

## Hecho desde la última auditoría (commits en main)

- **Reporte organizacional narrado** — `GET /assignments/{id}/org-report`: métricas
  extendidas de cohorte + 5 secciones narradas (Gemini), guardia de cohorte,
  framing proceso-no-personas. Panel en HRDashboard con copia y descarga .md.
- **Auditor post-LLM** (`llm/audit.py`, contrato §4) y **caché de narrativa**
  (dispatcher, contrato §6). Contadores de observabilidad en `/health`.
- **Hash chain tamper-evident**: `audit_events` (cadena por empresa) y
  `event_audit_logs` (cadena por sesión). Verificación en `GET /audit/integrity`.
  Migración `a9c1d3e5f7b2` con backfill.
- **Hash chain — endurecimiento (paridad con VIGÍA)**: (1) anclaje HMAC keyed
  opcional (`entry_hmac = HMAC-SHA256(JANUS_HMAC_KEY, entry_hash)`; columna +
  migración `b7d4f2a9c1e8`) — sin clave, la cadena SHA-256 pura es recomputable
  por un atacante con acceso de escritura a la DB; con clave, no. (2) Verificador
  externo standalone stdlib-only (`scripts/verify_audit_chain.py` + `GET
  /audit/export`) — verificación independiente del backend. (3) `verify_chain`
  acumula TODOS los eslabones inválidos (antes se detenía en el primero);
  expuesto en `GET /audit/integrity` (`errors[]`).
  Config: `export JANUS_HMAC_KEY=<hex>` (o `JANUS_HMAC_KEY_FILE=<ruta>`).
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

---

## 1. Infraestructura (P0, no bloqueante) — DB dev sin alembic_version

El esquema dev se construyó a mano; las migraciones ya están consolidadas.
**Acción (elegir una):**

```bash
# a) conservar datos actuales: marcar la base como migrada hasta la revisión
#    previa al hash chain y aplicar solo la nueva
alembic stamp f1a3b5c9d02e
alembic upgrade head          # aplica a9c1d3e5f7b2 (hash chain + backfill)

# b) rebuild limpio (descarta datos dev)
alembic upgrade head
```

La migración del hash chain (`a9c1d3e5f7b2`) backfillea las cadenas para las
filas existentes — el orden es created_at/id por cadena.

---

## 2. Diferido (P2 — calidad, no urgente)

- **i18n del frontend**: HRDashboard y paneles nuevos están hardcodeados en ES
  (el flujo de participante sí usa i18n). Los directorios `backend/app/i18n/es|en`
  están vacíos.
- **Dedup de flujos de creación de sesión** (`sessions.py` vs `sim_sessions.py`,
  ~250 líneas) — **excluido explícitamente** en la tanda anterior; mantener la
  decisión salvo cambio de criterio. Son dos identidades distintas (user_id vs
  token) con CHECK constraint XOR.
- **Export PDF** del informe organizacional (hoy: Markdown descargable).
- **Telemetría producto** (posthog está en dependencias, sin eventos emitidos).
