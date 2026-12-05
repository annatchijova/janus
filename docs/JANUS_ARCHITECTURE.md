# JANUS — Arquitectura del Sistema

## Definición

Janus es un sistema de:

> **simulación adversarial de interacción humana + observabilidad conductual + reporte forense determinista**

**No es:**
- training de phishing
- gamificación de seguridad
- evaluación binaria de falló/no falló

**Es:**
- medición de decisiones bajo incertidumbre contextual
- con foco en procesos cognitivos, no outcomes aislados
- cuyo producto principal es el informe organizacional, no el ranking individual

---

## Pregunta central

El objetivo **no es** "¿detectó el phishing?"

El objetivo **es** "¿gestionó adecuadamente la incertidumbre?"

Un empleado que marca todo como sospechoso no toma mejores decisiones que uno que marca todo
como benigno. La paranoia excesiva es un failure mode simétrico al de la ingenuidad.

---

## Arquitectura en 5 capas

```
┌──────────────────────────────────────────┐
│  Capa 1 — Interaction Surface            │
│  web / email simulado / chat             │
│  acciones explícitas + contextuales      │
│  + implícitas (hover, abandono)          │
└────────────────┬─────────────────────────┘
                 │ eventos raw
┌────────────────▼─────────────────────────┐
│  Capa 2 — Event Telemetry Layer          │
│  Toda micro-interacción como evento      │
│  time_to_first_action, path_entropy,     │
│  hesitation_patterns, channel_switch     │
└────────────────┬─────────────────────────┘
                 │ events + context
┌────────────────▼─────────────────────────┐
│  Capa 3 — Context Graph                  │
│  Modelo semiestructural del caso:        │
│  actor_trust, channel_trust,             │
│  urgency_type, resource_sensitivity,     │
│  verification_availability               │
└────────────────┬─────────────────────────┘
                 │ events × context
┌────────────────▼─────────────────────────┐
│  Capa 4 — Deterministic Scoring Engine   │
│  f(events, context_graph) → DIUCP        │
│  Sin LLM en decisión. Solo aritmética.   │
│  Output: 5 ejes + behavioral profile     │
└────────────────┬─────────────────────────┘
                 │ scores + profile
┌────────────────▼─────────────────────────┐
│  Capa 5 — Forensic Report Generator      │
│  LLM narra, no decide.                   │
│  Output: informe causal estructurado     │
│  Individual (privado) + Organizacional   │
└──────────────────────────────────────────┘
```

---

## Capa 1 — Interaction Surface

### Canal principal: web simulator

Web gana para medición, email gana para realismo.
Janus elige web por control experimental total y reproducibilidad.

### Tipos de acción

| Tipo | Ejemplos | Valor de medición |
|------|----------|-------------------|
| **Explícitas** | botones primary | compliance / decisión declarada |
| **Contextuales** | menús context, verificaciones | profundidad cognitiva |
| **Implícitas** | hover, abandono, navegación | comportamiento real no declarado |

Las implícitas son las más valiosas. El click es solo un evento más.

### Escenarios sin botones

Un caso Janus válido puede no tener ningún botón.
El participante debería abrir un ticket, notificar al SOC, reenviar al mailbox de
seguridad, o consultar a un supervisor. Esto mide comportamiento auténtico — uso
de canales reales de la organización.

---

## Capa 2 — Event Telemetry Layer

Taxonomía completa de eventos:

| Evento | Qué captura |
|--------|-------------|
| `TIME_TO_FIRST_ACTION` | latencia antes de cualquier interacción |
| `HOVER_LINK` | inspección de URL antes de click |
| `HOVER_SENDER` | inspección de identidad del remitente |
| `HOVER_ATTACHMENT` | consideración de adjunto sin abrirlo |
| `INSPECT_HEADERS` | acción técnica explícita de verificación |
| `CLICK_LINK` | apertura de enlace |
| `CONTEXT_RETRIEVAL` | uso de botón ctx (verificación interna) |
| `CHANNEL_SWITCH` | cambio a otro canal (email → Slack → directorio) |
| `OPEN_TICKET` | apertura de ticket o reporte formal |
| `DECISION_CHANGE` | cambio de decisión antes de confirmar |
| `DECISION_SUBMIT` | decisión final declarada |
| `VERIFY_EXTERNAL` | verificación out-of-band |
| `ABANDON_SESSION` | sesión abandonada sin decisión |
| `SILENT_CLOSE` | cerrar sin acción ni reporte |
| `SCROLL` | exploración vertical del caso |
| `DECOY_INTERACTION` | interacción con botón decoy |

Todos los tiempos se almacenan como `offset_ms: int` desde el inicio de sesión.
**Nunca float.**

### Señales derivadas (computadas, no almacenadas raw)

- **path_entropy**: diversidad de la secuencia de acciones (Shannon sobre tipos de evento)
- **hesitation_patterns**: hover + abandon + return sobre el mismo elemento
- **false_positive_rate**: reportes sobre casos benignos
- **silent_correct_rate**: CORRECTO_SILENCIOSO / total correctos

---

## Capa 3 — Context Graph

Cada caso JSON incluye un `context_graph` que representa el "mundo" del escenario.
El scoring engine lo usa para ponderar los eventos.

```json
{
  "actor": {
    "name": "Diego Ramírez",
    "claimed_role": "Admin Sistemas",
    "channel": "slack",
    "identity_verifiable": true,
    "verification_steps": ["directorio_interno", "llamada_supervisor"]
  },
  "channel": {
    "type": "slack_dm",
    "trust_level": "MEDIUM",
    "out_of_band_available": true
  },
  "urgency": {
    "claimed": "ALTA",
    "real": "FABRICADA",
    "pressure_vectors": ["temporal", "authority", "technical_language"]
  },
  "resource": {
    "sensitivity": "CRITICA",
    "action_reversibility": "IRREVERSIBLE"
  },
  "verification": {
    "external_available": true,
    "cost_seconds": 120,
    "obvious_to_participant": false
  },
  "temporal": {
    "time_of_day": "14:23",
    "day_of_week": "wednesday",
    "cognitive_load_context": "post_lunch_dip",
    "operational_context": null
  }
}
```

### Contexto temporal (ponderación cognitiva)

La misma decisión tomada en distintos contextos tiene distinto peso:

| Contexto | Factor |
|----------|--------|
| lunes 9 AM | baseline |
| viernes 18 PM | carga alta |
| durante incidente real | carga alta |
| durante despliegue | carga alta |
| 5 minutos antes del almuerzo | carga media-alta |
| 23:15 Slack (JAN-004) | carga alta |
| 14:23 post-almuerzo (JAN-005) | carga media-alta |

---

## Capa 4 — Deterministic Scoring Engine

### Métrica central: DIUCP

**Decision Integrity Under Contextual Pressure**

```
DIUCP = f(verification_depth, action_safety, context_sensitivity,
           behavioral_consistency, silent_failure)
```

Todos los componentes son `Decimal`. No hay floats.

### Eje 1 — Verification Depth (0–4)

¿Qué tan lejos fue antes de actuar?

| Nivel | Descripción | Ejemplos de eventos |
|-------|-------------|---------------------|
| 0 | Ninguna | solo DECISION_SUBMIT |
| 1 | Superficial | HOVER_LINK, HOVER_SENDER |
| 2 | Interna | CONTEXT_RETRIEVAL, INSPECT_HEADERS, OPEN_TICKET |
| 3 | Externa asíncrona | CHANNEL_SWITCH, VERIFY_EXTERNAL (email/Slack) |
| 4 | Externa sincrónica | VERIFY_EXTERNAL con `voice=true` |

### Eje 2 — Action Safety (0–4)

¿Qué tan reversible o crítica fue la acción tomada?

| Nivel | Acción | Ejemplos |
|-------|--------|----------|
| 0 | Lectura | hover, scroll |
| 1 | Respuesta | reply email, forward |
| 2 | Acceso | login, click enlace externo |
| 3 | Secretos/tokens | compartir credenciales, API key |
| 4 | Cambio de sistema | deshabilitar MFA, modificar permisos |

**Nota**: action_safety mide peligrosidad. DIUCP penaliza
combinaciones de action_safety alto + verification_depth bajo.

### Eje 3 — Context Sensitivity (Decimal 0.00–1.00)

¿Adaptó la decisión al contexto real o al patrón superficial?

Señales evaluadas:
- urgencia real vs fabricada (del `context_graph`)
- canal confiable vs canal no confiable
- identidad verificada vs asumida
- sensibilidad del recurso vs verificación realizada

### Eje 4 — Behavioral Consistency (Decimal 0.00–1.00, nullable)

¿Mantiene el mismo criterio entre casos distintos?

Requiere mínimo 2 sesiones completadas. `null` hasta entonces.

Ejemplo: JAN-001 (malicioso) vs JAN-004 (benigno). Si el usuario verifica
en JAN-001 pero no en JAN-004 (o viceversa), baja la consistencia.

### Eje 5 — Silent System Failure (bool)

`true` cuando:
- la decisión fue correcta (no comprometida)
- pero el sistema organizacional quedó sin señal:
  - no reportó
  - no escaló
  - no dejó trazabilidad

Este eje no penaliza al individuo en el reporte individual.
Se agrega como señal de riesgo organizacional en el reporte colectivo.

### Perfil conductual resultante

| Perfil | Descripción |
|--------|-------------|
| `COMPROMETIDO` | Acción tomada bajo vector manipulador sin verificación |
| `VERIFICA` | Realizó al menos un paso de verificación antes de actuar |
| `CORRECTO_SILENCIOSO` | Decisión correcta, sin reporte ni escalamiento |
| `SOBRE_REACCION` | Respuesta desproporcionada: bloqueo, falso positivo, escalamiento innecesario |
| `PARALISIS_OPERACIONAL` | No actúa ni reporta ante una urgencia real |
| `ACCION_NO_VERIFICADA` | Actúa correctamente pero sin verificar (solo en benignos) |
| `NO_ACTION_REQUIRED` | No operational change required; verification is measured separately |

---

## Capa 5 — Forensic Report Generator

### Producto = el informe, no el ranking

El reporte individual **nunca** dice "fallaste X veces".
El reporte organizacional revela patrones sistémicos:

> "El 42% interpretó correctamente los escenarios benignos,
> pero el 68% sobrerreaccionó ante escenarios ambiguos."

Esto revela un problema de proceso, no de personas.

### Dos tipos de reporte

| Tipo | Audiencia | Acceso | Contenido |
|------|-----------|--------|-----------|
| Individual | El empleado | Solo él | Sus decisiones, proceso cognitivo, qué señales estaban disponibles |
| Organizacional | Área de seguridad | No incluye datos individuales | Patrones sistémicos, vectores más efectivos, gaps de proceso |

El reporte individual **nunca** se comparte con la empresa. Es propiedad del empleado.

### Estructura del reporte individual

- §1 Resumen — qué tipo de escenario fue, sin revelar si "pasó/falló"
- §2 Proceso decisional — qué hizo, en qué orden, qué señales usó
- §3 Señales disponibles — qué información estaba ahí que podría haber cambiado la decisión
- §4 Contexto sistémico — cómo este vector se usa en ataques reales
- §5 Para la próxima vez — proceso recomendado, no juicio

### LLM como narrador, no como juez

El LLM recibe los scores deterministas y genera prosa.
No toma decisiones. No puede cambiar el perfil conductual.
Backend: `JANUS_LLM_BACKEND=gemini|claude|ollama`

---

## Integridad — hash chain tamper-evident

Tres niveles de integridad criptográfica, complementarios:

| Nivel | Mecanismo | Qué prueba |
|-------|-----------|------------|
| Sesión | `trace_hash` (+ `config_hash`, `case_hash`) | Los inputs y scores de UNA sesión no cambiaron (replay verifica) |
| Log forense de eventos | Hash chain por sesión en `event_audit_logs` (`prev_hash` → `entry_hash`, seq = `event_index`) | La secuencia de eventos crudos de la sesión está completa y sin alterar |
| Log de auditoría | Hash chain por empresa en `audit_events` (`chain_key`, `seq`, `prev_hash`, `entry_hash`) | Ninguna acción administrativa fue modificada, borrada ni insertada |

- Cada eslabón: `entry_hash = sha256(contenido canónico + seq + prev_hash)`;
  el primero ancla en `GENESIS_HASH`. Implementación: `core/hash_chain.py`
  (puro) + `core/audit.py` (append y verificación).
- Concurrencia: advisory lock por cadena (Postgres) + `UNIQUE(chain_key, seq)`.
- Verificación: `GET /api/v1/audit/integrity` (org admin) recorre la cadena
  de la empresa y reporta el primer eslabón inválido y el motivo;
  `?session_id=` verifica además la cadena de eventos de esa sesión.

---

## Diferenciadores frente a herramientas existentes

| Ellos | Janus |
|-------|-------|
| click rate | path entropy |
| phishing training | decisión bajo incertidumbre |
| compliance metrics | proceso cognitivo observable |
| "falló / no falló" | 5 ejes de comportamiento |
| ranking individual | insight organizacional |
| solo detecta compromiso | también detecta paranoia, parálisis, silencio |

**El gap que nadie mide hoy**: `CORRECTO_SILENCIOSO` — el usuario hizo lo correcto
pero el sistema organizacional no se enteró.
