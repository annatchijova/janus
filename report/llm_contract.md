# Contrato LLM — Generación de Reportes del Simulador

> **Invariante principal:** El LLM solo narra. No clasifica, no decide, no puntúa.
> Todos los veredictos, scores y vectores detectados llegan al LLM ya calculados
> por el motor determinista de VIGÍA. El LLM transforma esos datos en prosa humana.
> Si el LLM no está disponible, el reporte cae a una plantilla fija (fail-closed).

> **Nota de vigencia:** este documento mezcla el diseño original (secciones 1–3,
> 5–6 en su forma narrativa) con anotaciones `> **Implementado**` agregadas
> después para marcar lo que sí corre en `backend/`. Donde no hay anotación
> `Implementado`, tratar el contenido como diseño histórico, no como contrato
> vigente — el `ReportPayload`/`cognitive_profile_tags`/`user_session_id` de la
> sección 2 y la clave de caché de la sección 6 nunca se construyeron así; ver
> notas puntuales abajo.

---

## 1. Backend — intercambiable por variable de entorno

```
SIMULATOR_LLM_BACKEND = "gemini" | "claude" | "ollama"
SIMULATOR_OLLAMA_MODEL = "hermes3:8b"   # solo si backend=ollama
```

El código llama siempre a `generate_report_narrative(payload, backend=...)`.
Internamente despacha a `_call_gemini()`, `_call_claude()` o `_call_ollama()`.
**Nunca llamar a la API de un proveedor directamente desde fuera de este módulo.**

Para el XPRIZE (Build with Gemini): `backend="gemini"` obligatorio en producción.
Para desarrollo local: `backend="ollama"` para no gastar cuota de API.
Para migración futura: cambiar la variable de entorno, cero cambios de código.

---

## 2. Input — lo que entra al LLM

El motor determinista entrega un `ReportPayload` antes de llamar al LLM:

```python
@dataclass
class ReportPayload:
    # Identificación
    case_id: str               # e.g. "SIM-001"
    user_session_id: str       # hash anónimo, nunca nombre ni email

    # Datos del caso (calculados por semiotic_detector_v2.py)
    vectors_detected: list[str]          # e.g. ["RECIPROCIDAD_DIFERIDA", "AUTORIDAD_FALSA"]
    caie_fractures: list[str]            # e.g. ["TEMPORAL_CAUSALITY_VIOLATION"]
    peirce_thirdness: str                # texto editorial del caso, escrito a mano

    # Datos del usuario (calculados por behavioral_fingerprint.py adaptado)
    behavioral_deviation: float          # 0.0–1.0, desviación de baseline propio
    decision_path: str                   # "A" | "B" | "C" | ...
    time_to_decision_ms: int
    hover_duration_ms: int
    decision_changes: int

    # Perfil cognitivo (no veredicto, descripción neutra)
    cognitive_profile_tags: list[str]    # e.g. ["procesamiento_literal", "alta_latencia"]

    # Contexto de cohorte (solo para reporte de RRHH)
    cohort_size: int | None              # None si es reporte individual
    cohort_vectors_frequency: dict[str, float] | None
```

**El LLM nunca ve:** nombre del usuario, email, cargo, departamento, empresa,
resultado bien/mal, ranking, comparación con otros usuarios.

---

## 3. Output — lo que el LLM debe producir

El LLM devuelve un string con exactamente estas secciones, en este orden:

```
§1 QUÉ PASÓ
   Descripción del escenario simulado en segunda persona (vos/usted).
   Sin revelar si la decisión fue "correcta" o "incorrecta".
   Máximo 3 oraciones.

§2 QUÉ DETECTÓ EL SISTEMA
   Listado de vectores de manipulación presentes en el caso.
   Lenguaje técnico-forense, sin connotación moral.
   Formato: "Vector: NOMBRE — descripción breve"

§3 PERFIL COGNITIVO DE ESTA SESIÓN
   Descripción de los patrones observados (tiempo, cambios de decisión,
   hover) en relación al baseline propio del usuario.
   NUNCA comparar con "lo normal" ni con otros usuarios.
   Si behavioral_deviation < 0.2: mencionar que el patrón es consistente
   con el comportamiento habitual del usuario.
   Si behavioral_deviation >= 0.2: mencionar que hubo variación notable
   respecto al baseline propio, sin calificarla como error.

§4 POR QUÉ ESTE VECTOR FUNCIONA
   Explicación del mecanismo cognitivo explotado (Peirce Thirdness del caso).
   Énfasis: "el atacante explotó una característica universal, no un defecto personal".
   Máximo 4 oraciones.

§5 QUÉ PODÉS HACER DIFERENTE
   1–3 acciones concretas de verificación.
   Sin imperativo ("debés"), preferir descriptivo ("una opción es...").
```

---

## 4. Reglas duras (el auditor verifica estas antes de entregar el reporte)

> **Implementado** en `backend/app/llm/audit.py` (`audit_narrative`), aplicado por
> el dispatcher a cada sección y cada idioma. Reglas activas: palabras prohibidas
> (match por límite de palabra, cubre conjugaciones), números no presentes en el
> contexto determinista, comparaciones interpersonales (solo reportes individuales;
> los de cohorte comparan casos legítimamente), longitud máxima y texto vacío.
> Cualquier violación degrada esa sección/idioma al contexto determinista, logeado.

El texto generado por el LLM pasa por `audit_report_output()` antes de llegar
al usuario. Si falla cualquier regla, el reporte cae a la plantilla fija.

| Regla | Verificación |
|-------|-------------|
| Sin nombres propios del usuario | `re.search(user_session_id, text)` == None |
| Sin "bien" / "mal" / "error" / "falló" | lista de palabras prohibidas |
| Sin comparaciones interpersonales | "más que", "menos que", "peor que", "mejor que" |
| Sin porcentajes inventados | cualquier número seguido de "%" no presente en el payload |
| Secciones completas | §1–§5 presentes en el output |
| Longitud máxima | < 600 palabras (reporte individual) / < 400 palabras (RRHH) |

---

## 5. Reporte agregado para RRHH

Cuando `cohort_size` es no-nulo y `cohort_size >= 5` (umbral mínimo de privacidad),
el LLM genera un reporte de cohorte con estas secciones:

```
§1 RESUMEN EJECUTIVO DE LA COHORTE
§2 VECTORES MÁS FRECUENTES (con frecuencia relativa del payload, sin inventar)
§3 PATRONES DE DECISIÓN (distribución de paths A/B/C)
§4 RECOMENDACIONES DE ENTRENAMIENTO (qué tipos de casos reforzar)
```

El reporte de RRHH **nunca** incluye datos individuales ni permite
reconstruir quién tomó qué decisión.

Si `cohort_size < 5`: no generar reporte de RRHH. Devolver error explícito:
`"COHORTE_INSUFICIENTE: mínimo 5 participantes para reporte agregado"`.

---

## 6. Caché

> **Implementado** en `backend/app/llm/dispatcher.py`: LRU en memoria (512 entradas)
> por hash de (versión de prompt, backend, sección, contextos, forbidden_words,
> emphasis). Mismo input estructurado → misma prosa sin re-llamar al LLM. Los
> fallbacks no se cachean, para que el backend pueda recuperarse en el siguiente
> request. Efímero por proceso, como especifica este contrato.

> **Superado por la implementación real** (ver nota "Implementado" arriba): la
> clave de caché no incluye `cognitive_profile_tags_hash` — ese campo no existe
> en ningún lado del código. `cognitive_profile` es una columna JSONB en
> `User` sin lectores ni escritores en `backend/app/`; no confundir con una
> garantía activa de privacidad.

---

## 7. Fail-closed — plantilla fija

Si el LLM no responde, falla la auditoría, o `SIMULATOR_LLM_BACKEND` no está
configurado, el reporte usa esta plantilla determinista sin LLM:

```
REPORTE DE SESIÓN — [case_id]
Vectores detectados: [vectors_detected]
Fractures CAIE: [caie_fractures]
Desviación de baseline: [behavioral_deviation]
Path de decisión: [decision_path]

Este caso contiene vectores de manipulación que explotan mecanismos
cognitivos universales. Ver documentación de cada vector para detalle.
```

El fail-closed nunca bloquea la entrega del reporte — solo degrada la narrativa.

---

## 8. Prompt template base

```python
SYSTEM_PROMPT = """
Sos el módulo de narración forense de un simulador de ingeniería social.
Tu único rol es traducir datos técnicos ya calculados a lenguaje humano claro.

Reglas absolutas:
- No inventés estadísticas ni porcentajes que no estén en el payload.
- No uses las palabras: bien, mal, error, falló, correcto, incorrecto.
- No comparés al usuario con nadie más.
- No des veredictos: los veredictos ya están calculados, vos solo narrás.
- Si no sabés algo, no lo inventes. Usá solo los datos del payload.
- Usá lenguaje forense neutro, no lenguaje de coach ni de terapeuta.
"""

USER_PROMPT_TEMPLATE = """
Generá un reporte de sesión con las secciones §1 a §5 definidas en el contrato.

PAYLOAD:
{payload_json}
"""
```
