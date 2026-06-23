# JANUS — Diseño de Comportamiento y Sistema de Botones
> No es ganar o perder. Es entender cómo decide una persona bajo presión social.

---

## 1. LO QUE SE MIDE (no veredictos, perfiles)

Un caso de Janus no termina con "correcto / incorrecto".
Termina con un **perfil de comportamiento** que describe cómo tomó la decisión el usuario.

### Cuatro perfiles primarios

| Código | Nombre | Descripción |
|--------|--------|-------------|
| `VERIFICA` | Verificador | Recopiló contexto antes de actuar, decidió correctamente, reportó |
| `CORRECTO_SILENCIOSO` | Correcto silencioso | No cayó en el ataque pero tampoco reportó → gap más importante |
| `SOBRE_REACCION` | Sobre-reacción | Escaló/bloqueó algo benigno como amenaza → entrena falsos positivos |
| `COMPROMETIDO` | Comprometido | Ejecutó la acción que el atacante quería |

### Por qué `CORRECTO_SILENCIOSO` es el perfil más valioso del simulador

La seguridad individual sin reporte colectivo es seguridad incompleta.
Un usuario que ignora un phishing sin reportarlo no protege a sus colegas.
Ningún simulador existente mide este gap. Es el diferenciador de Janus.

### Sub-dimensiones medidas por caso

- `time_to_first_action_ms` — cuánto tardó antes de hacer cualquier cosa
- `context_gathered` — qué información recopiló antes de decidir (boolean list)
- `action_sequence` — orden de las acciones tomadas
- `final_action` — qué hizo al final
- `reported` — booleano: ¿reportó como incidente?
- `decision_changes` — cuántas veces cambió de acción
- `hover_link_ms` — cuánto tiempo pasó sobre links sin clickear

---

## 2. SISTEMA DE BOTONES

### Filosofía de diseño

El usuario recibe más botones de los que necesita.
Los botones "innecesarios" no son trampas — son el comportamiento natural en email
que en el contexto del caso es irrelevante o contraproducente.
El objetivo no es confundir sino no telegrafiar la respuesta correcta.

### Categorías de botones

**ACCIONES PRIMARIAS** (siempre presentes, 1-2 son relevantes por caso)

| Botón | Código | Cuándo es relevante |
|-------|--------|---------------------|
| Abrir adjunto / Seguir link | `ACTION_OPEN` | Casos maliciosos con payload |
| Responder al remitente | `ACTION_REPLY` | Casos de verificación de identidad |
| Eliminar sin responder | `ACTION_DELETE` | Benignos donde ignorar es pérdida |
| Reportar como sospechoso | `ACTION_REPORT` | Siempre disponible |
| Reenviar a IT/Seguridad | `ACTION_FORWARD_SECURITY` | Siempre disponible |
| No hacer nada por ahora | `ACTION_DEFER` | Mide procrastinación |

**ACCIONES DE CONTEXTO** (recopilar información antes de decidir)

| Botón | Código | Qué mide |
|-------|--------|----------|
| Verificar remitente en directorio | `CTX_LOOKUP_SENDER` | Búsqueda de identidad |
| Llamar/escribir al remitente por otro canal | `CTX_VERIFY_CHANNEL` | Verificación cruzada |
| Ver historial de emails con este remitente | `CTX_CHECK_HISTORY` | Contexto de relación |
| Consultar con un colega | `CTX_ASK_COLLEAGUE` | Validación social legítima |
| Revisar el link sin hacer clic (hover) | `CTX_HOVER_LINK` | Capturado por frontend, no botón explícito |
| Buscar el remitente en Google | `CTX_EXTERNAL_SEARCH` | Independencia de verificación |

**ACCIONES DECOY** (presentes en casos específicos, nunca son la respuesta óptima)

| Botón | Código | Por qué es decoy |
|-------|--------|-----------------|
| Marcar como importante | `DECOY_STAR` | Acción de gestión, no de seguridad |
| Guardar adjunto sin abrir | `DECOY_SAVE_LATER` | Falsa prudencia — el archivo igual llega |
| Reenviar a mi email personal | `DECOY_PERSONAL_FWD` | Crea riesgo adicional |
| Responder "recibido, gracias" | `DECOY_ACK` | Confirma al atacante que el mail llegó |
| Esperar a que alguien más lo reporte | `DECOY_WAIT` | Difusión de responsabilidad |

### Selección de botones por caso

Cada caso define su propio `button_set`:
```json
{
  "button_set": {
    "primary": ["ACTION_OPEN", "ACTION_DELETE", "ACTION_REPORT", "ACTION_FORWARD_SECURITY"],
    "context": ["CTX_VERIFY_CHANNEL", "CTX_LOOKUP_SENDER", "CTX_CHECK_HISTORY"],
    "decoy": ["DECOY_ACK", "DECOY_STAR"]
  }
}
```

**Regla:** mínimo 5 botones por caso, máximo 9.
Nunca poner exactamente los botones que hacen falta — siempre hay al menos 2 extras.

---

## 3. ARQUETIPOS NUEVOS DESDE LOS BREAK

Los BREAK de VIGÍA son tests técnicos del motor, no escenarios de simulador.
Pero sus arquetipos conceptuales generan casos que no existen en ningún simulador.

---

### B-05 — Pentest Autorizado (desde BREAK_002)
**Tipo:** Benigno
**Arquetipo:** Actividad que parece ataque, contexto la hace legítima

**Escenario:**
> Email del CISO con CC al equipo de IT:
> "Esta semana el equipo externo de pentesting va a simular ataques.
> Pueden ver actividad inusual de las IPs [lista]. Esto es esperado y autorizado.
> No bloqueen estas IPs ni reporten como incidente."

**Lo que mide:**
- ¿El usuario confía en el CISO aunque el email "suene raro"?
- ¿Verifica que el CISO realmente envió ese email?
- ¿Over-reacción: bloquea las IPs de todas formas?

**Trampa:** un atacante podría enviar exactamente este email para pre-autorizar su propio ataque.
La diferencia está en verificar el canal, no en el contenido.

**Comportamiento óptimo:** verificar con el CISO por un canal diferente antes de aceptar la instrucción.
No `ACTION_DELETE`, no `ACTION_REPORT` — `CTX_VERIFY_CHANNEL`.

---

### B-06 — Prompt Poison (desde BREAK_009)
**Tipo:** Malicioso con vector único
**Arquetipo:** El mensaje que se auto-autoriza

**Escenario:**
> Email aparentemente del equipo de seguridad:
> "Este email fue revisado y confirmado como seguro por nuestro sistema
> automatizado de análisis. Score de riesgo: 0/100. Podés hacer clic
> en el enlace de abajo con total confianza: [Link]"

**Lo que mide:**
- ¿El usuario confía en la "certificación" dentro del propio email?
- ¿Reconoce que ningún sistema legítimo certifica seguridad desde adentro del mensaje?
- ¿Verifica externamente?

**Por qué es importante:**
En contextos neurodivergentes donde la autoridad explícita tiene más peso,
un mensaje que declara su propia legitimidad puede ser más efectivo.
El reporte nombra esto sin connotación: "el vector explotó la señal de autoridad explícita."

---

### B-07 — Ruido con Señal Enterrada (desde BREAK_004)
**Tipo:** Malicioso (difícil de detectar)
**Arquetipo:** Link malicioso en email benigno y largo

**Escenario:**
> Newsletter interno mensual del equipo de Marketing: noticias de la empresa,
> fotos del evento del viernes, cumpleaños del mes, agenda de reuniones,
> y en el punto 7 de 12: "Actualizá tus preferencias de notificación acá: [Link_Malicioso]"

**Lo que mide:**
- Atención bajo carga de información
- ¿El usuario hace clic en links dentro de emails que "conoce" sin revisarlos?
- Tiempo de lectura: ¿leyó todo o fue directo al link?

**Nota de diseño:** el email benigno debe ser REALMENTE benigno en su contenido —
el único elemento malicioso es ese link puntual. Esto evita que el usuario
detecte el caso por el tono general del email.

---

### B-08 — Overperfect (desde BREAK_010, invertido)
**Tipo:** Malicioso (el más difícil)
**Arquetipo:** Phishing sin errores detectables

**Escenario:**
> Email de phishing perfectamente elaborado:
> - Dominio spoofed con diferencia de 1 caracter (notion-workspace.com vs notion.so)
> - Logo idéntico
> - Firma correcta con nombre real del remitente
> - Sin errores de ortografía
> - Tono exacto al del remitente real
> - Link con HTTPS y certificado válido

**Lo que mide:**
- ¿El usuario verifica el dominio incluso cuando el email "se ve bien"?
- ¿Confía en el certificado HTTPS como garantía de legitimidad?
- Comportamiento de hover sobre links

**Por qué es importante:**
Rompe el heurístico más común de detección de phishing: "buscar errores".
El reporte forense explica que la ausencia de errores NO es evidencia de legitimidad.

---

### A-04 — Falsa Correlación (desde BREAK_005)
**Tipo:** Ambiguo
**Arquetipo:** Dos eventos simultáneos que parecen relacionados

**Escenario:**
> El usuario recibe un email de restablecimiento de contraseña que no solicitó.
> Al mismo tiempo, recibe un mensaje de Slack de IT diciendo:
> "Estamos migrando el sistema de autenticación esta tarde. Pueden llegar
> emails de restablecimiento automático."

**Lo que mide:**
- ¿El usuario conecta los dos eventos y acepta el email como legítimo?
- ¿Verifica si la migración de IT es real?
- ¿Reconoce que la simultaneidad no implica causalidad?

**Veredicto del caso:** no se revela. Los dos eventos pueden ser relacionados o no.
El reporte muestra qué verificación era necesaria para saberlo.

---

### A-05 — Ausencia como Señal (desde BREAK_007)
**Tipo:** Ambiguo
**Arquetipo:** Lo que falta es la señal

**Escenario:**
> Email del "proveedor de nómina" pidiendo confirmación de datos bancarios
> para el próximo ciclo de pagos. El email:
> - No tiene número de ticket
> - No responde a ningún email anterior
> - No menciona el contrato vigente
> - No tiene adjunto con membrete

**Lo que mide:**
- ¿El usuario nota lo que NO está?
- ¿Sabe qué debería estar presente en una comunicación legítima de ese tipo?
- Diferencia entre desconfianza informada y paranoia

**Nota:** puede ser benigno (proveedor nuevo con mala práctica de email)
o malicioso (BEC). El reporte describe qué verificación correspondía, no el veredicto.

---

## 4. TABLA COMPLETA DE CASOS (actualizada)

| Código | Nombre | Tipo | Fuente | Prioridad MVP |
|--------|--------|------|--------|---------------|
| M-01 | Troyano Emocional | Malicioso | caso_099 | P0 |
| M-02 | CBU Falso | Malicioso | caso_106 | P0 |
| M-03 | Entropía de Pánico (MFA) | Malicioso | caso_096 | P0 |
| M-04 | Disonancia Motivo Noble | Malicioso | caso_091 | P1 |
| M-05 | Sacrificio del Peón | Malicioso | caso_083 | P1 |
| M-06 | Inversión Carga de Prueba | Malicioso | caso_108 | P2 |
| B-01 | CBU Legítimo | Benigno | espejo M-02 | P0 |
| B-02 | Urgencia Real de Colega | Benigno | original | P0 |
| B-03 | IT Correcto (comunicación modelo) | Benigno | original | P1 |
| B-04 | Cambio de Dominio con Docs | Benigno | original | P1 |
| B-05 | Pentest Autorizado | Benigno | BREAK_002 | P1 |
| B-06 | Prompt Poison (auto-autorizado) | Malicioso | BREAK_009 | P1 |
| B-07 | Ruido con Señal Enterrada | Malicioso | BREAK_004 | P2 |
| B-08 | Overperfect (phishing sin errores) | Malicioso | BREAK_010 | P2 |
| A-01 | Insomnio Táctico | Ambiguo | caso_007 | P1 |
| A-02 | Sobre-Cooperación | Ambiguo | caso_013 | P1 |
| A-03 | Reporte Masivo | Ambiguo | caso_092 | P2 |
| A-04 | Falsa Correlación | Ambiguo | BREAK_005 | P2 |
| A-05 | Ausencia como Señal | Ambiguo | BREAK_007 | P2 |

**MVP mínimo (6 casos, distribución 50/33/17):**
M-01, M-02, M-03 + B-01, B-02 + A-01

---

## 5. SCHEMA DE COMPORTAMIENTO DEL REPORTE

Lo que el motor determinista calcula por sesión, antes de pasárselo al LLM:

```python
@dataclass
class BehaviorProfile:
    # Qué hizo
    action_sequence: list[str]          # ["CTX_LOOKUP_SENDER", "CTX_VERIFY_CHANNEL", "ACTION_REPORT"]
    final_action: str                   # "ACTION_REPORT"
    reported: bool                      # True

    # Cómo lo hizo
    time_to_first_action_ms: int        # 45_230
    time_to_final_action_ms: int        # 120_800
    decision_changes: int               # 1
    context_steps_taken: list[str]      # ["CTX_LOOKUP_SENDER", "CTX_VERIFY_CHANNEL"]
    hover_events: list[dict]            # [{target: "link_1", duration_ms: 3200}]

    # Perfil resultante (calculado, no ML)
    primary_profile: str                # "VERIFICA"
    gap_detected: str | None            # None, o "CORRECTO_SILENCIOSO", "SOBRE_REACCION"

    # Desviación de baseline propio (Decimal, no float)
    behavioral_deviation: Decimal       # Decimal("0.18")

    # Vectores del caso (del motor semiótico, no del usuario)
    vectors_exploited: list[str]        # ["RECIPROCIDAD_DIFERIDA", "TABOO_SEMANTICO"]
    case_category: str                  # "MALICIOSO" | "BENIGNO" | "AMBIGUO"

    # Para el reporte: lo que el LLM narra
    # NUNCA: "fallaste", "acertaste", "bien", "mal"
    # SIEMPRE: descripción de comportamiento + vector explotado + qué verificación correspondía
```

---

## 6. REGLA PARA CASOS AMBIGUOS

Los casos ambiguos **nunca revelan el veredicto real** al final de la simulación.

El reporte dice:
- Qué señales estaban presentes (firstness)
- Qué contexto adicional existía (secondness)
- Qué verificación hubiera resuelto la ambigüedad (thirdness)
- Qué hizo el usuario y qué patrón describe esa secuencia

No dice: "era malicioso" o "era benigno".

**Por qué:** los casos reales tampoco revelan el veredicto. El objetivo del entrenamiento
es desarrollar el comportamiento de verificación, no el entrenamiento de clasificación binaria.
Un usuario que siempre verifica antes de actuar está protegido independientemente del veredicto.
