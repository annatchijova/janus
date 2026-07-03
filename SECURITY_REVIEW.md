# Revisión de Seguridad — Janus

**Fecha:** 2026-07-02
**Alcance:** capa de autenticación, aislamiento multi-tenant, webhooks de
facturación, capa LLM y determinismo del scoring del backend
(`backend/app/`, ~15k líneas).
**Método:** revisión de código endpoint por endpoint (subagente + verificación
manual) + reproducción de cada bug antes de arreglarlo. Todo lo corregido tiene
test de regresión.

> **Conclusión:** el backend está bien construido. La capa de auth (Clerk RS256),
> los webhooks (Stripe/svix con firma verificada), la capa LLM (fail-closed,
> auditada, sin PII) y el determinismo del scoring (`Decimal`, `trace_hash` con
> `sort_keys`) son sólidos. Se encontraron y corrigieron **4 bugs reales** (uno
> de aislamiento multi-tenant de severidad ALTA) y **1 de configuración**;
> una segunda pasada de determinismo sobre el core (consistency, context_graph,
> noise_model, calibration) corrigió **4 hallazgos más (D1–D4)**. Quedan
> **2 ítems** que requieren decisión de producto/despliegue.

---

## Corregido

### H1 · Aislamiento multi-tenant: `company_id` nunca se escribía (ALTO)
**`sim_sessions.py`, `sessions.py`, migración `c8e5a3b1d9f4`**

Los dos flujos de creación de `SimulationSession` nunca seteaban `company_id`,
pero SEIS endpoints de admin filtran por `SimulationSession.company_id ==
company.id` (GET /sessions, GET /sessions/{id}, reports, replay, bundle,
companies, users). Con la columna siempre NULL, el aislamiento era **ilusorio**
(atado a una columna desconectada del tenant real) y **funcionalmente roto**
(fail-closed: los admins no veían ninguna sesión).

**Fix:** el flujo token setea `company_id = assignment.company_id`; migración de
backfill para filas existentes desde la relación real (token→assignment→company
o user→company). `company_id` es el tenant, no identifica al participante — no
viola la privacidad token-based (el CHECK constraint es token_id XOR user_id).
Tests: `tests/test_session_tenant_isolation.py`.

### H2 · Demo `POST /sessions` sin auth: fuga cross-user + idempotency replay (ALTO)
**`sessions.py`, `schemas.py`**

El endpoint del demo público NO tiene autenticación, pero confiaba en el
`user_id` del body:
- **Fuga cross-user**: un caller no autenticado pasaba el `user_id` de una
  víctima registrada y recibía su `behavioral_consistency` derivada del historial.
- **Envenenamiento**: la sesión se atribuía al `user_id` de la víctima,
  corrompiendo su historial de consistencia futuro.
- **Idempotency replay cross-tenant**: el lookup por `Idempotency-Key` era
  global; reusar/adivinar un key ajeno devolvía el resultado completo de otra
  sesión (diucp, profile, hashes).

**Fix (opción demo-público, no rompe el frontend):** el endpoint ya no confía
en el `user_id` del cliente — toda sesión creada acá es anónima (user_id/
company_id NULL, sin consistencia por historial). El tráfico legítimo del demo
usa UUIDs aleatorios (ya anónimos); solo se neutraliza la impersonación. El
replay de `Idempotency-Key` se ata al `case_id` del request.
Tests: `tests/test_session_tenant_isolation.py::TestDemoSessionIsAnonymous`,
`::TestIdempotencyFingerprint`.

### H3 · Audit de Stripe: `previous_seats` siempre 0
**`stripe_webhook.py`**

`_handle_subscription_deleted` leía `company.seats_purchased` para el audit
DESPUÉS de ponerlo en 0 → `meta.previous_seats` era siempre 0, perdiendo cuántos
asientos se cancelaban. **Fix:** capturar el valor antes de resetearlo.
Tests: `tests/test_stripe_webhook.py`.

### H4 · Docstring engañoso en `users.py` (riesgo latente de IDOR)
El docstring decía "No company_id scoping" pero el código SÍ filtra por company
(correcto). Un refactor que confiara en el docstring convertiría
`GET /users/{id}/profile` en un IDOR de perfiles cross-empresa. **Fix:**
docstring corregido para marcar el filtro como control de acceso obligatorio.

### H5 · Determinismo: replay no reproducía el `trace_hash` para eventos fuera de orden (ALTO)
**`event_normalizer.py`**

El path de creación (`event_processing.normalize_events`) ordena los eventos
canónicos por `offset_ms` (sort estable) antes de scorear/hashear. El path de
replay desde raw_events (`event_normalizer.normalize_batch`) NO ordenaba —
preservaba el orden de entrada. Para cualquier sesión cuyos eventos raw no
llegaron en orden cronológico, el replay producía una secuencia distinta →
**distinto `trace_hash` y distinto score DIUCP** → el replay NO reproducía la
sesión original, rompiendo la invariante de reproducibilidad forense que
sostiene todo el hash chain (un caso re-scoreado no cuadraría con su sello).

Los tests de replay existentes no lo cazaban porque usaban eventos ya
ordenados. **Fix:** `normalize_batch` ordena por `offset_ms` con sort estable
(empates preservan orden de entrada, igual que la creación). Test de regresión:
`tests/test_replay.py::test_replay_desde_raw_ordena_por_offset_como_creacion`
(verifica igualdad de `trace_hash` y `diucp` entre creación y replay con
eventos fuera de orden).

Nota relacionada (no bug hoy): `normalize_events` (creación) tiene un path de
passthrough para strings de `EventType` canónicos y un path de "unknown→dropped"
que `normalize_batch` (replay) no tiene — pero replay opera sobre `RawEvent`
tipados, así que esos paths no se ejercitan en replay. Documentar si el formato
de raw almacenado cambia.

### D1 · Ventana de consistency no determinista bajo empates de `started_at`
**`sessions.py`, `sim_sessions.py`, `users.py`, `me.py`**

Las cuatro queries de la ventana de `behavioral_consistency` ordenaban solo por
`started_at`, sin desempate. Dos sesiones con el mismo timestamp (import batch,
resolución gruesa del reloj) hacían no determinista tanto la membresía en el
borde del `LIMIT 10` como el orden dentro de la ventana → la misma historia
podía producir consistencies distintas entre lecturas. **Fix:** `id` como clave
secundaria de orden en los cuatro sitios (determinista, sin significado
semántico).

### D2 · El perfil calculaba la ventana de consistency distinto que la creación
**`users.py`, `me.py`**

El path de creación (`sim_sessions.py`) toma las últimas N sesiones **con
diucp** (filtro `IS NOT NULL` en SQL antes del `LIMIT`). Los endpoints de
perfil cortaban las últimas N sesiones y recién después descartaban las de
`diucp` NULL (posibles en filas legacy `COMPLETED`). Con una fila NULL
reciente: ventana de N-1 scores que además expulsa un score viejo que la
creación SÍ incluye → el perfil mostraba una consistency **distinta de la que
se inyecta en la próxima sesión del participante**, contradiciendo su propio
contrato documentado. **Fix:** ambos endpoints filtran primero las sesiones
scoreadas y toman las últimas N de esa lista. Test:
`tests/test_api_users.py::TestBehavioralConsistency::test_window_matches_creation_path_with_null_diucp_rows`.

### D3 · `compute_behavioral_consistency` dependía del contexto Decimal global
**`consistency.py`**

Solo `sqrt()` corría bajo `localcontext(prec=28)`; mean, varianza y la división
final usaban el contexto ambiente. Cualquier código (o librería) que mutara
`getcontext()` cambiaba silenciosamente el resultado para los mismos scores —
violación de determinismo. **Fix:** toda la computación corre bajo el contexto
explícito prec=28. Test:
`tests/test_consistency.py::test_immune_to_global_decimal_context_mutation`.

### D4 · `weight_sensitivity` aceptaba e ignoraba parámetros del modo "full re-score"
**`calibration.py`** (tooling offline, no está en el path sellado)

La firma aceptaba `events_list`/`contexts`/`decisions`/`branches_list` para un
modo "full re-score" documentado pero jamás implementado — los parámetros se
ignoraban en silencio. También `base_weight_set` se asignaba y nunca se usaba
(la aproximación de primer orden es independiente de los pesos base). **Fix:**
parámetros muertos retirados; el docstring declara el re-score como trabajo
futuro en lugar de prometerlo.

### C1 · Rate limiting global detrás del load balancer (Cloud Run)
**`backend/Dockerfile`**

El rate limiter usa `get_remote_address` (por IP). El Dockerfile corría uvicorn
sin `--proxy-headers`, así que detrás del frontend de Cloud Run
`request.client.host` era la IP del balanceador → TODO el tráfico se trataba
como un solo cliente y los límites por-IP de los endpoints LLM se volvían
globales. **Fix:** `--proxy-headers --forwarded-allow-ips='*'` en el CMD de
producción (seguro en Cloud Run: solo el frontend de Google alcanza el
contenedor y setea X-Forwarded-For con la IP real).

---

## Verificado como sólido (sin cambios)

- **Auth Clerk** (`clerk_auth.py`): JWT RS256 con firma verificada contra el
  JWKS, `org_role == "org:admin"` y `is_active` chequeados; `require_super_admin`
  usa `hmac.compare_digest` para la key legacy. (Nota menor: no valida `iss`,
  pero la clave está pineada al JWKS de un único Clerk → redundante.)
- **Webhooks**: Stripe (`stripe.Webhook.construct_event`) y Clerk (svix
  `Webhook.verify`) verifican firma y son fail-closed si falta el secret.
- **IDOR de sesiones**: replay/bundle/reports scopean por `company_id`;
  sim_report valida ownership por `token_id`; audit_api usa el JOIN
  token→assignment→company. Todos correctos.
- **Endpoints de agregación** (insights/org_report/trends): verifican
  `Assignment.company_id == company.id` antes de agregar; el helper
  `collect_assignment_metrics` solo recibe assignments ya verificados.
- **Capa LLM** (`llm/`): fail-closed al contexto determinista, auditoría post-LLM
  (números inventados, palabras prohibidas, comparaciones), y el contexto es
  **agregado de cohorte** — sin PII individual. Las sesiones son anónimas
  (token-based), así que no fluyen nombres/emails/IDs al proveedor externo.
- **Determinismo del scoring** (`scoring.py`, `decision_trace.py`): `Decimal`
  en todo el pipeline (sin float), `trace_hash` sobre JSON canónico con
  `sort_keys=True`. La reproducibilidad que sostiene el hash chain se mantiene.

---

## Escala (pasada 3 — "miles de usuarios")

### E1 · Rate limiter por instancia
`Limiter` sin `storage_uri` → contadores en memoria POR INSTANCIA: en Cloud Run
con N instancias los límites por-IP se multiplican por N y se resetean en cada
deploy. **Fix:** `JANUS_RATELIMIT_STORAGE_URI` (default `memory://`, sin cambio
de comportamiento); producción multi-instancia debe apuntar a
Redis/Memorystore (`redis://<host>:6379`).

### E2 · Pool de DB sin pre-ping ni recycle
Conexiones cortadas por el idle timeout de Cloud SQL producían 500s aleatorios
bajo tráfico real. **Fix:** `pool_pre_ping=True`, `pool_recycle` (default 1800s)
y pool dimensionable vía `JANUS_DB_POOL_SIZE`/`JANUS_DB_MAX_OVERFLOW`.
Regla: `pool_size × max_instances < max_connections` de la Cloud SQL instance.

### E3 · Paginación inestable en `GET /sessions`
`ORDER BY started_at DESC` sin desempate → bajo empates de timestamp, filas
salteadas o duplicadas entre páginas. **Fix:** `id DESC` como clave secundaria
(la misma clase de bug que D1).

### E4 · Índices compuestos para los hot paths
Los índices simples (company_id, user_id) obligaban a un sort de todas las
filas del tenant en cada página del listado y en cada ventana de consistency.
**Fix:** migración `d9f6b4a2c7e0`: `(company_id, started_at, id)` y
`(user_id, started_at, id)` — el ORDER BY se sirve desde el índice. El path por
token ya estaba cubierto por el UNIQUE `(token_id, case_id)`.

### E5 · `GET /audit/export` sin límite
Cargaba la cadena completa de la empresa en una sola respuesta. **Fix:**
paginación `from_seq`/`limit` (máx 10 000/página) + `next_from_seq`; el
verificador externo ahora acepta segmentos (ancla el `prev_hash` declarado del
primer registro y lo reporta como NOTE — el contenido del segmento se verifica
completo, y el linkage inter-página se chequea comparando contra el
`entry_hash` final de la página anterior).

### P2 · Validación de `iss`/`azp` — IMPLEMENTADO (opt-in)
`JANUS_CLERK_ISSUER` (valida `iss` vía PyJWT, fail-closed una vez configurado)
y `JANUS_CLERK_AUTHORIZED_PARTIES` (el claim `azp` debe estar en la lista —
mitiga tokens legítimos de Clerk emitidos para otra aplicación). Vacíos por
default: cero cambio de comportamiento hasta que se configuren.
Tests: `tests/test_clerk_auth_hardening.py`.

### P1 · Historial de usuario autenticado — IMPLEMENTADO
Decisión de producto (2026-07): sí. `POST /api/v1/me/sessions`
(`me_sessions.py`): la identidad sale EXCLUSIVAMENTE del JWT de Clerk
(`require_clerk_user`) — un `user_id` en el body se ignora (la clase de bug
H2). `token_id=NULL`, `company_id` del usuario (CHECK `token_xor_user`),
consistency con la misma ventana/desempate que el resto del sistema (D1/D2),
`Idempotency-Key` con binding `case_id`+`user_id` (un key ajeno no replica la
sesión de otro usuario). Repetir un caso está permitido: el re-test
longitudinal es el objetivo. Tests: `tests/test_me_sessions.py`.

---

## Pendiente — requiere decisión

(vacío — P1 y P2 resueltos en 2026-07)
