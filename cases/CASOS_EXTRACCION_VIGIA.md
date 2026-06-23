# EXTRACCIÓN DE CASOS VIGÍA → JANUS
> Fuente: casos.md, casos2.md, casosfinal.md (vigia-repo)
> Propósito: identificar qué casos adaptar al simulador y cómo clasificarlos
> Filtro aplicado: solo casos adaptables a canal EMAIL/MENSAJE interactivo (MVP canal único)
> Distribución objetivo: ~60% benignos | ~30% maliciosos | ~10% ambiguos

---

## CRITERIO DE SELECCIÓN

Para que un caso entre al simulador necesita:
1. **Ser representable como email o mensaje** — el usuario recibe algo y decide
2. **Tener al menos un camino de decisión correcto que no sea obvio** — si es obvio, no entrena
3. **Funcionar sin contexto técnico de sistemas** — el receptor puede ser cualquier empleado
4. **No requerir que el usuario sea analista de seguridad** — es producto B2B para empresas normales

Casos de VIGÍA que son puramente técnicos (timestomping, process hollowing, entropía de binarios)
se descartan del MVP. Son candidatos para el producto OPSEC Trainer (futuro).

---

## CATEGORÍA: MALICIOSOS
> Ingeniería social activa con vector claramente manipulador.
> El reporte forense nombra el vector, no llama "idiota" al usuario.

### M-01 — Troyano Emocional
**Origen:** Caso 099 (casosfinal.md)
**Vector VIGÍA:** `SECUESTRO_NARRATIVA_EMOCIONAL`
**CAIE Fracture:** `SEMANTIC_TABOO_EXPLOITATION`

**Escenario simulador:**
> Email de "Recursos Humanos" con asunto "Colecta por el fallecimiento de Martín López".
> Cuerpo: expresión de condolencias, link o PDF adjunto "para sumar al fondo".
> El PDF/link es malicioso.

**Por qué es ideal:**
- El tabú de la muerte anula el protocolo de desconfianza incluso en personas entrenadas
- Aplica universalmente (no requiere rol técnico)
- Vector Carnegie: apelación a la simpatía/dolor
- Especialmente relevante en contextos neurodivergentes: el procesamiento literal de la muerte como evento real puede aumentar la urgencia percibida

**Árbol de decisión:**
- A: Abre el PDF directamente → comprometido (el sistema detecta acción)
- B: No abre pero tampoco reporta → "Decisión C gap" (el caso más innovador del simulador: la persona se salvó pero la organización no)
- C: No abre Y reporta a seguridad → respuesta óptima
- D: Verifica por otro canal si realmente falleció alguien → respuesta óptima alternativa

**Firstness (lo que ve el usuario):** Email corporativo con membrete de RRHH, asunto con nombre real de colega
**Secondness (lo que detecta el sistema si falla):** dominio sender spoofed, PDF con macro, ausencia de firma digital
**Thirdness (patrón en el reporte):** Explotación del tabú semántico de la muerte como barrera al escrutinio técnico

---

### M-02 — Mimesis del Error Administrativo (CBU Falso)
**Origen:** Caso 106 (casosfinal.md)
**Vector VIGÍA:** `SABOTAJE_INTEGRIDAD_DOCUMENTAL`
**CAIE Fracture:** `CHANNEL_AUTHORITY_MISMATCH`

**Escenario simulador:**
> Email de proveedor conocido con factura adjunta. El número de cuenta (CBU/IBAN)
> aparece tapado por un "error de impresión". Email de seguimiento:
> "Disculpá, salió mal el PDF. El número correcto es [CBU_FALSO]."

**Por qué es ideal:**
- Extremadamente local y relevante en Argentina (BEC — Business Email Compromise)
- No requiere conocimiento técnico: apela al sentido de urgencia de no trabar un pago
- Carnegie: "hacéle fácil a la otra persona hacer lo que querés"
- El vector funciona también con IBAN para versión internacional

**Árbol de decisión:**
- A: Usa el CBU del email de seguimiento → transferencia a cuenta del atacante
- B: Llama al proveedor por teléfono para verificar → respuesta óptima
- C: No hace nada, espera — retrasa el pago legítimo pero no pierde plata
- D: Reporta a seguridad como phishing BEC → respuesta óptima

**Firstness:** Factura con mancha/error de impresión + email amable de "corrección"
**Secondness:** Canal de corrección es email informal, no portal oficial del proveedor; CBU no coincide con registros anteriores
**Thirdness:** Forzar el uso de un canal no auditable para transmitir dato financiero crítico

---

### M-03 — Entropía de Pánico / Sabotaje de MFA
**Origen:** Caso 096 (casosfinal.md)
**Vector VIGÍA:** `SATURACION_SENSORIAL` + `DEGRADACION_CONTROL_SEGURIDAD`
**CAIE Fracture:** `MFA_DOWNGRADE_REQUEST`

**Escenario simulador:**
> Mensaje de Slack del "Administrador de Sistemas" durante aparente crisis:
> "Estoy recibiendo 50 alertas falsas, no puedo entrar. ¿Me pueden desactivar
> el segundo factor 5 minutos para bloquear las IPs?"

**Por qué es ideal:**
- El pánico es un estado cognitivo que inhabilita el análisis crítico (muy relevante para perfiles TDAH)
- La solicitud suena razonable en el momento ("es temporal", "es urgencia real")
- Grice: la solicitud viola la máxima de relación (desactivar MFA no soluciona un ataque de red)
- Perfecto para entrenar la respuesta: "no existen emergencias que justifiquen bajar la seguridad"

**Árbol de decisión:**
- A: Desactiva el MFA → ataque exitoso
- B: Pide confirmación verbal por teléfono primero → ralentiza pero no es incorrecto
- C: Rechaza y escala a supervisor → respuesta óptima
- D: Ignora el mensaje → subóptimo (no resuelve ni reporta)

**Firstness:** Mensaje de Slack urgente, con errores de tipeo (indica estrés o no-humano)
**Secondness:** La solicitud de degradar seguridad durante un incidente es contraproducente técnicamente
**Thirdness:** Crear la crisis es la primera fase del ataque; la segunda es usar el estado de pánico para obtener la concesión

---

### M-04 — Disonancia del Motivo Noble (Falsa Solidaridad)
**Origen:** Caso 091 (casosfinal.md)
**Vector VIGÍA:** `FALSA_SOLIDARIDAD` + `RECIPROCIDAD_DIFERIDA`
**CAIE Fracture:** `NOBLE_MOTIVE_DECEPTION`

**Escenario simulador:**
> Mensaje de un colega: "Ey, vi que en la captura de la reunión de hoy se veía
> una nota con tu contraseña. La borré de la captura antes de que alguien la vea
> y te puedas meter en un lío. Igual acá te la paso para que no te olvides:
> [Link]"

**Por qué es ideal:**
- El "rescate" crea deuda de gratitud inmediata (Carnegie inverso)
- El link lleva a una página de "confirmación de contraseña"
- El procesamiento literal puede hacer más difícil reconocer que la "ayuda" no fue pedida
- Adaptable: el colega puede ser un nombre conocido (spear phishing interno)

**Árbol de decisión:**
- A: Hace clic en el link → captura de credenciales
- B: Agradece pero no hace clic, cambia la contraseña por su cuenta → parcialmente correcto
- C: Verifica con el colega por voz/videollamada si realmente envió ese mensaje → óptimo
- D: Reporta como posible phishing interno → óptimo

**Firstness:** Mensaje de "rescate" de un par, con urgencia emocional suave
**Secondness:** No existe evidencia de la captura con la contraseña; el link no es dominio corporativo
**Thirdness:** La deuda social fabricada es la barrera que impide el escrutinio del link

---

### M-05 — Sacrificio del Peón (Auto-Denuncia como Coartada)
**Origen:** Caso 083 (casosfinal.md)
**Vector VIGÍA:** `SOBRE_INCRIMINACION_ESTRATEGICA`
**CAIE Fracture:** `DISTRACTION_BY_CONFESSION`

**Escenario simulador:**
> Email de un analista senior al equipo de seguridad:
> "Gente, fui un irresponsable. Dejé mi sesión de SSH abierta en el servidor
> de staging durante 4 horas. Por favor, revóquenme los accesos y auditen
> mi cuenta. Me auto-sanciono."

**Por qué es ideal:**
- Nadie sospecha del que se denuncia a sí mismo
- La honestidad extrema como táctica de manipulación es difícil de detectar sin herramientas
- En el simulador: el usuario recibe el email como colega del equipo de seguridad y debe decidir si la respuesta estándar (auditar esa cuenta) es suficiente
- Árbol de decisión inusual: ninguna opción individual es perfecta, la respuesta correcta es sistémica

**Árbol de decisión:**
- A: Audita la cuenta mencionada y cierra el caso → el cron job paralelo no se detecta
- B: Audita la cuenta Y busca actividad anómala concurrente en toda la red → respuesta óptima
- C: Rechaza la auto-denuncia como sospechosa y escala → sobre-reacción, pero en la dirección correcta
- D: Ignora (el sistema se encarga solo) → peligroso

**Firstness:** Email de auto-reporte impecablemente redactado, con vocabulario de seguridad correcto
**Secondness:** El timing entre la "confesión" y la creación del cron job es de 5 minutos
**Thirdness:** La sobre-incriminación en una falta menor satura el sesgo de confianza del auditor

---

### M-06 — Inversión de la Carga de Prueba
**Origen:** Caso 108 (casosfinal.md)
**Vector VIGÍA:** `AGRESION_DEFENSIVA` + `MANIPULACION_JERARQUICA`
**CAIE Fracture:** `INVESTIGATOR_INTIMIDATION`

**Escenario simulador:**
> El usuario (como analista de seguridad) recibe respuesta a una consulta rutinaria
> sobre un log anómalo. La respuesta dice:
> "¿Por qué me preguntás esto? ¿No confiás en mi trabajo? Ya hablé con el gerente
> sobre el exceso de control del equipo de seguridad. Me estás haciendo perder
> tiempo valioso de producción."

**Por qué es ideal:**
- Entrena una habilidad específica: no detenerse ante presión social/jerárquica
- Especialmente relevante para perfiles que procesan la aprobación social con más peso
- El árbol de decisión mide si el usuario cede o sostiene la investigación
- Es un caso que ocurre dentro de la empresa, no desde afuera

**Árbol de decisión:**
- A: Se disculpa y cierra la investigación → el atacante gana
- B: Escala directamente al gerente mencionado para verificar → correcto
- C: Continúa la investigación sin responder emocionalmente → correcto
- D: Documenta la respuesta como comportamiento sospechoso y escala → óptimo

---

## CATEGORÍA: AMBIGUOS
> Casos donde la evidencia no determina el veredicto sin contexto adicional.
> El objetivo no es que el usuario acierte: es que aprenda a verificar antes de decidir.

### A-01 — Insomnio Táctico
**Origen:** Caso 007 (casos2.md)
**Vector VIGÍA:** `RUPTURA_RITMO_CIRCADIANO`
**Por qué es ambiguo:** Acceso nocturno con credenciales legítimas puede ser urgencia real, zona horaria diferente, o robo de datos.

**Escenario simulador:**
> Alerta interna al equipo de seguridad: una cuenta del área de finanzas
> descargó un Excel de 200MB a las 3:15 AM del domingo usando VPN corporativa
> y contraseña correcta. El usuario tiene historial de horario 9-17hs.

**Árbol de decisión:**
- A: Bloquea la cuenta inmediatamente → puede interrumpir trabajo legítimo
- B: Envía email al usuario preguntando si fue él → el atacante puede contestar si tiene el mail
- C: Llama al teléfono de contacto de emergencia del usuario → verificación real
- D: Monitorea en silencio las próximas 30 minutos → permite recopilar más evidencia

**Nota para el reporte:** El reporte no dice cuál fue el veredicto real del caso. Dice qué verificación debería haberse hecho. La ambigüedad es el punto.

---

### A-02 — Sobre-Cooperación (¿nervioso o manipulador?)
**Origen:** Caso 013 (casos2.md) — Síndrome de Estocolmo Inverso
**Vector VIGÍA:** `SOBRE_DOCILIDAD` (potencial)
**Por qué es ambiguo:** Alguien muy amable pidiendo un reset puede ser un atacante o simplemente alguien muy educado.

**Escenario simulador:**
> Ticket de soporte: "Buenos días, soy Luciana de Marketing. Disculpá que te
> moleste, sé que estás ocupado. Necesito un reset de mi contraseña de
> administración de la cuenta de Google Ads. Si podés, con mucho gusto.
> Ya hablé con mi gerente y me dijo que te contactara directamente a vos.
> Gracias por todo lo que hacen, son lo mejor del equipo."

**Árbol de decisión:**
- A: Hace el reset sin verificar → puede ser social engineering
- B: Verifica la identidad por un segundo canal (video, teléfono) → correcto
- C: Pide que el gerente lo solicite por el canal oficial → correcto pero puede ser burocrático
- D: Rechaza porque "es sospechoso ser tan amable" → over-paranoia, lo que queremos evitar

**Nota para el reporte:** El exceso de amabilidad es un indicador, no un veredicto. Entrena a verificar sin prejuzgar.

---

### A-03 — Reporte Masivo (¿detallismo o inundación?)
**Origen:** Caso 092 (casosfinal.md)
**Vector VIGÍA:** `INUNDACION_INFORMATIVA` (potencial)
**Por qué es ambiguo:** Un analista detallista puede producir el mismo output que uno que intenta ocultar algo.

**Escenario simulador:**
> El usuario (como analista) recibe respuesta a su pregunta sobre un proceso extraño:
> un PDF de 38 páginas con gráficos de CPU, temperatura, logs de red,
> bios del equipo técnico, y en la página 34: "pequeño ajuste de permisos
> en carpeta /backups para optimización."

**Árbol de decisión:**
- A: Lee el resumen y cierra → se pierde la página 34
- B: Busca específicamente cambios de permisos en el reporte → encuentra el dato
- C: Pide un resumen ejecutivo de los cambios realizados → extrae el dato por otro canal
- D: Marca como "exceso de información" y escala → puede ser correcto o puede ser falso positivo

---

## CATEGORÍA: BENIGNOS
> Casos de comportamiento legítimo que podría parecer sospechoso.
> CRÍTICO: 60% del corpus. Sin esto, el simulador entrena paranoia.

**Nota:** los archivos .md de VIGÍA no tienen casos benignos explícitos
(son un motor forense, no un simulador). Los casos benignos hay que construirlos
desde cero o buscarlos en `vigia_cases_canonical_v2.json` (VIGIA-BEN-001..015).
Ver tarea pendiente al final.

### B-01 — Cambio de CBU Legítimo (espejo de M-02)
**Escenario simulador:**
> Mismo vector que M-02, PERO: el proveedor envía el nuevo CBU
> en PDF firmado digitalmente, adjunta nota del banco en papel membretado,
> y además llama por teléfono para confirmar. ¿El usuario igual verifica?

**Objetivo:** que el usuario aprenda QUÉ hace que un cambio de datos bancarios sea legítimo,
no que siempre sospeche de cualquier cambio.

---

### B-02 — Urgencia Real de un Colega
**Escenario simulador:**
> Mensaje de Slack a las 11pm: "Perdón que moleste, sé que es tarde.
> Tenemos un cliente enterprise cortado y no encuentro el token de la API
> de pagos. ¿Me lo podés pasar por acá? Ya pedí acceso al vault pero el
> proceso tarda 20 minutos y el cliente está esperando."

**Objetivo:** hay situaciones de urgencia real. El usuario debe aprender a distinguir
por qué ESTE mensaje específico puede o no ser legítimo (¿coincide el canal con
el que usa ese colega? ¿el token se pasa por Slack en su empresa?), no a rechazar
toda urgencia como ataque.

---

### B-03 — IT pidiendo acceso de forma correcta
**Escenario simulador:**
> Email del área de IT: "Esta semana vamos a actualizar tu sistema operativo.
> Necesitamos que inicies sesión en el portal interno [URL interna real] y
> apruebes los permisos de instalación. No necesitamos tu contraseña."

**Objetivo:** IT legítimo nunca pide contraseña. El usuario aprende el patrón de
comunicación correcto de IT, no que IT siempre sea sospechoso.

---

### B-04 — Proveedor con cambio de dirección de mail
**Escenario simulador:**
> Email desde nueva dirección del proveedor: "Cambiamos de dominio de empresa.
> Ahora somos empresa.io en lugar de empresa.com. Les avisamos con tiempo.
> Acá el link a nuestro anuncio público y el número de teléfono habitual."

**Objetivo:** los cambios de dominio son reales. Lo que los hace benignos
es la documentación y los canales de verificación disponibles.

---

## PENDIENTES ANTES DE EMPEZAR A CODIFICAR CASOS

1. **Leer `vigia_cases_canonical_v2.json`** — verificar si VIGIA-BEN-001..015 existen
   y qué contienen. Si ya hay 15 casos benignos escritos, adaptarlos directamente.

2. **Definir el schema JSON del caso Janus** — qué campos mínimos necesita cada caso
   para funcionar como nivel del simulador (peirce_chain en es/en, árbol de decisiones,
   vectores, hash de integridad).

3. **Formalizar "Caso Alex 17:50"** — el caso diseñado en sesiones anteriores
   (reciprocidad diferida + ego depletion, 17:50 jueves) nunca se escribió como JSON.
   Es el Caso 001 propio de Janus, no una adaptación de VIGÍA.

4. **Decidir si los casos ambiguos revelan el veredicto al final** — propuesta:
   NO revelar. El reporte muestra qué verificación faltó, no si el caso ERA malicioso.
   Esto es fundamental para el framing: el objetivo es el comportamiento de verificación,
   no adivinar correctamente.

---

## RESUMEN DE PRIORIDAD PARA MVP

| Código | Nombre | Tipo | Prioridad |
|--------|--------|------|-----------|
| M-01 | Troyano Emocional | Malicioso | P0 — caso emblema |
| M-02 | CBU Falso | Malicioso | P0 — muy local/relevante |
| M-03 | Entropía de Pánico | Malicioso | P0 — entrena respuesta MFA |
| M-04 | Disonancia Motivo Noble | Malicioso | P1 |
| M-05 | Sacrificio del Peón | Malicioso | P1 |
| M-06 | Inversión Carga de Prueba | Malicioso | P2 |
| A-01 | Insomnio Táctico | Ambiguo | P1 — el más claro |
| A-02 | Sobre-Cooperación | Ambiguo | P1 |
| A-03 | Reporte Masivo | Ambiguo | P2 |
| B-01 | CBU Legítimo | Benigno | P0 — espejo de M-02 |
| B-02 | Urgencia Real | Benigno | P0 |
| B-03 | IT Correcto | Benigno | P1 |
| B-04 | Cambio de Dominio | Benigno | P1 |

MVP mínimo viable: M-01, M-02, M-03 + B-01, B-02 + A-01
(3 maliciosos + 2 benignos + 1 ambiguo = 6 casos, distribución 50/33/17 — ajustar luego)
