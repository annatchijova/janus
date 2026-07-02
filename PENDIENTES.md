# Pendientes — Janus

Estado al 2026-06-26. Auditoría de arquitectura previa al frontend ("ajustar arquitectura
e inconsistencias antes de pasar a la web/visible").

---

## 0. Listo para commitear (P1 — hecho y verificado, 527 tests passing)

Cambios en working tree, **sin commitear todavía**. Hacer UN commit con los tres:

- **P1.5 — state machine evitada.** `sessions.py:408` y `sim_sessions.py:353` ya no
  setean `status = SessionStatus.SCORED` directo; ahora pasan por
  `apply_transition(session_record, SessionStatus.SCORED)`. SUBMITTED→SCORED es válido →
  comportamiento idéntico, pero la mutación queda centralizada/validada.
  Imports de `apply_transition` agregados en ambos archivos.
- **P1.6 — `report_generated_at` nunca escrito.** `reports.py` ahora setea
  `session.report_generated_at = datetime.now(timezone.utc)` dentro de la transición
  SCORED→REPORTED (idempotente: solo en el primer reporte, no se pisa al regenerar).
  Import de `datetime, timezone` agregado.
- **P1.4 — pesos DIUCP duplicados.** Eliminados los defaults `0.35/0.30/0.20/0.15` del
  dataclass `DiucpWeightSet` (`scoring.py:56-60`); ahora campos requeridos. `config.py`
  (`JANUS_DIUCP_W_*`) queda como única fuente. `calibration_id` conserva su default.

**Acción:** revisar `git diff`, correr `python -m pytest -q` (baseline 527) y commitear.

---

## 1. Decisión pendiente — P1.7 SOBRE_REACCION

**No es bug. Recomendación: no tocar el heurístico.**

- El fallback heurístico (`scoring.py:452-469`) produce solo 5 de 6 perfiles;
  SOBRE_REACCION nunca sale de ahí.
- Motivo estructural: SOBRE_REACCION = sobrerreaccionar a un mensaje **legítimo**.
  Detectarlo exige el ground truth de legitimidad del caso, que el fallback **no recibe**
  (solo ve `verification_depth`, `action_safety`, `events`).
- El perfil **sí es alcanzable por el camino primario** (`case_branches`, líneas 443-450):
  un caso benigno define una rama con `behavioral_profile: SOBRE_REACCION`. El fallback
  solo corre cuando faltan datos de rama.

**Opciones para la noche:**
- (a) Dejarlo como está (recomendado).
- (b) Documentar en un comentario que el fallback es deliberadamente parcial
  (no puede inferir legitimidad).

---

## 2. Follow-up de infraestructura (P0, no bloqueante)

- **Dev DB `janus` sin tabla `alembic_version`.** El esquema dev se construyó a mano con
  scripts standalone, no vía Alembic. Las migraciones ya están consolidadas en
  `alembic/versions/` (split-brain resuelto, verificado end-to-end en DB throwaway).
  **Acción:** rebuild limpio con `alembic upgrade head`, o `alembic stamp head` si se
  quiere conservar los datos actuales. Decidir cuál.

---

## 3. P2 — diferido (calidad/arquitectura, no urgente)

- **Uniformidad de `forbidden_words`** entre casos (revisar formato/convención consistente).
- **Test directory-wide de casos**: cargar y validar todo el directorio de casos en un solo
  test (hoy se prueban casos sueltos).
- **Wiring de la capa report-policy**: conectar la política de reporte (capa 5) que hoy está
  parcialmente desacoplada.

---

## 4. Excluido explícitamente (decidido, NO hacer salvo cambio de criterio)

- **#8 — dedup de los dos flujos de creación de sesión** (`sessions.py` create_session vs
  `sim_sessions.py`, ~250 líneas duplicadas). Fuera de scope de esta tanda. Si se retoma,
  evaluar costo/beneficio: son dos identidades distintas (user_id vs token anónimo) con
  CHECK constraint XOR, no es copy-paste trivial.

---

## 5. Después de cerrar arquitectura — frontend ("web/visible")

Recién acá arranca lo visible (la UI se dejó deliberadamente para el final). No detallado
todavía; definir alcance cuando lo anterior esté cerrado.
