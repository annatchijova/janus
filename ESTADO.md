# Janus — estado del repositorio

Relevado el 2026-11-30 contra el commit `26184eb`. Todo lo que sigue se
verificó ejecutando, no leyendo.

---

## 1. Estado: funciona

```
730 passed, 2 skipped, 1 warning in 2.13s
```

El código **no está roto, está sin tocar**. Son cosas muy distintas. El
último trabajo real es de julio; desde entonces solo hubo cambios de
documentación.

139 archivos Python, 39 archivos de test, 13 migraciones de Alembic, 16
casos en `cases/`.

**Sobre el último commit (`26184eb`, "docs: remove obsolete event
references").** Es el mismo patrón que en PUENTE, donde un cambio
equivalente dejó el código apuntando a un proyecto Firebase inexistente.
Acá se revisó: toca `README.md`, `NUEVO/ARQUITECTURA_PRODUCCION.md` y
una **línea de comentario** en `backend/app/config.py`. Sin cambios
funcionales. No hay nada que revertir.

---

## 2. Dependencias

### Se usan (aunque el import no esté a la vista)

Varias se importan de forma perezosa dentro de funciones, o entran por
configuración y no por `import`. Un grep ingenuo las marca como
sobrantes y no lo son:

| Paquete | Dónde | Cómo |
|---|---|---|
| `fastapi`, `pydantic` | 26 / 14 archivos | directo |
| `sqlalchemy` | 34 archivos | directo |
| `asyncpg` | `config.py` | driver en la URL: `postgresql+asyncpg://` |
| `alembic` | `alembic/versions/` | 13 migraciones |
| `uvicorn` | `Dockerfile`, `docker-compose.yml` | comando de arranque |
| `svix` | `api/v1/webhooks.py:67` | import perezoso; firma de webhooks de Clerk |
| `anthropic` | `llm/backends.py` | import perezoso |
| `google-generativeai` | `llm/backends.py` | import perezoso |
| `posthog` | `telemetry.py:43` | import perezoso |
| `weasyprint` | `core/pdf_render.py:181` | import perezoso; necesita libpango del sistema |
| `stripe` | `api/v1/stripe_webhook.py:45` | directo |
| `httpx`, `PyJWT`, `slowapi` | varios | directo |

### Sobra

- **`babel`** — cero referencias en todo el repo. El i18n se resuelve
  por otro lado. Se puede sacar de `pyproject.toml`.

### Lo que hace falta *para lo que querés hacer ahora*

Para generar reportes reales con agentes **no necesitás casi nada de
esto**. El subconjunto mínimo:

```
fastapi, uvicorn, pydantic, pydantic-settings,
sqlalchemy, asyncpg, alembic,
httpx
```

Clerk, Stripe, PostHog, WeasyPrint y Resend son de producción, no de
generación de reportes. Todos degradan solos si no están configurados:
el patrón en este repo es import perezoso + fallback, no crash.

---

## 3. ¿Se puede enchufar cualquier API?

**Casi.** El despachador conmuta con `JANUS_LLM_BACKEND`:

```
gemini          → Google Gemini (async nativo)
claude          → Anthropic (sync en thread pool)
ollama          → local
cualquier otro  → FALLBACK determinista
```

**No hay backend de OpenAI.** Cero referencias en el repo. Pero
agregarlo es barato: el contrato de un backend es una función

```python
def backend(system, user, context_es, context_en, *, api_key, model) -> tuple[str, str]
```

y `_parse_json_output()` ya hace el resto. Son unas 25 líneas en
`backend/app/llm/backends.py` más una rama en el despachador.

### Lo que importa más que el modelo

El LLM **no es el producto**. El reporte se calcula de forma
determinista y el modelo solo lo narra. Y lo narrado pasa por
`llm/audit.py`, que lo rechaza si:

- usa palabras prohibidas,
- inventa números que no estaban en el contexto,
- compara participantes entre sí,
- se pasa de largo.

Si la auditoría rechaza, se entrega el contexto determinista sin prosa.
Fail-closed, y queda contado en `_stats`.

Dos consecuencias para tu plan:

1. **Tus 100 USD rinden muchísimo.** Son llamadas cortas por sección,
   con caché por input estructurado. No es un chat.
2. **El techo de calidad lo pone el núcleo determinista, no el
   modelo.** Si un reporte sale pobre, el problema casi nunca va a ser
   OpenAI vs Gemini: va a ser qué métricas produce el núcleo. Eso es
   buena noticia — es lo que podés arreglar vos.

---

## 4. Cómo guarda los datos

**Postgres**, vía SQLAlchemy async + asyncpg. Sin ORM mágico: modelos
tipados con `Mapped[...]`.

### La decisión que más vale: la PII no está en la base

La tabla `users` tiene **columnas para identificar, no para describir**:

```
id · clerk_user_id · company_id · locale · cognitive_profile · is_active · created_at
```

**No hay nombre. No hay email.** La identidad vive en Clerk; Janus
guarda un identificador opaco. Para un producto B2B que mide conducta de
empleados, eso es lo que separa "vendible" de "no me lo aprueba el área
legal del cliente".

**La excepción:** `assignment.recipient_emails` sí guarda correos (para
enviar las invitaciones). Es el único lugar con PII directa. Vale
documentarlo explícito en el README comercial, y decidir si se purga
cuando el assignment expira.

### Cadena de hash

`audit_event` y `event_audit` llevan `prev_hash` / `entry_hash` / `seq`.
Hay un verificador en `scripts/verify_audit_chain.py`.

### Privacidad de cohorte

`core/cohort_privacy.py` bloquea el **ataque de diferenciación**: dos
releases que individualmente cumplen el mínimo de cohorte pero que,
restados, aíslan a una persona.

El docstring documenta la limitación que *no* cubre (la misma cohorte
creciendo en el tiempo) y dice por qué: cerrarla requeriría privacidad
diferencial real con ruido calibrado. Eso es exactamente la postura
honesta que usás en el resto de tus repos.

---

## 5. El patrón de privacidad que ya tenés, y que conviene nombrar

Mirando `continuum`, `locoporcolt` y `janus` juntos aparece **una sola
idea**, resuelta tres veces:

**continuum** — el núcleo determinista decide *antes* de llamar al
modelo. La narración es opcional, sin estado y sin trazas; apagarla
cambia las palabras, nunca las fuentes ni el permiso. La bitácora
registra que hubo narración y cuántas fuentes, *nunca la pregunta ni el
texto*.

**locoporcolt** — la foto del CLU se borra en la misma transacción que
registra el veredicto, y un `CHECK` de Postgres hace que una fila
resuelta que todavía tenga la imagen sea un estado que la base rechaza.
Tu frase: *"retention is not a promise the application code has to
keep."* Y leer una foto se audita **antes** de servir los bytes: si la
auditoría falla, no se entrega.

**janus** — la PII no está en la base, la cohorte no se puede
des-anonimizar por resta, y la prosa del LLM se audita y cae a
determinista.

> **El principio común: la privacidad la sostiene algo que no se puede
> olvidar.** Una restricción de base, una tabla sin la columna, un
> núcleo que ya decidió. Nunca la disciplina de quien escribe el código
> después.

Eso es un argumento comercial, no solo técnico. Es la diferencia entre
"tenemos una política de privacidad" y "el sistema no puede violarla
aunque quiera". Para Janus vendido a empresas, y para Fracture
comercial, es probablemente lo más fuerte que tenés para mostrar.

---

## 6. Para generar reportes con agentes

El camino ya existe y no hay que inventarlo: `sim_auth.py`,
`sim_sessions.py` y `sim_report.py` son el flujo que usa un participante
externo con un token de simulación. Tus agentes entran por ahí, igual
que entraría una persona.

Hace falta, en este orden:

1. **Levantar Postgres y correr las migraciones** (hay 13).
2. **Crear una empresa y un assignment** — `scripts/admin.py` ya hace
   aprobación de empresas por CLI.
3. **Un runner de agentes** que pida un token, reciba el caso, y emita
   los mismos eventos que emite el frontend.
4. **Un backend de OpenAI** si querés usar tus créditos para la
   narrativa (~25 líneas).

El punto 3 es el único trabajo real: hay que saber exactamente qué
eventos espera `event_normalizer.py`. Eso se lee de los tests, que son
730 y pasan — o sea que el contrato está escrito y verificado.

**Y la aclaración que ya tenés decidida:** que los participantes fueron
agentes y no personas tiene que estar en el reporte mismo, no solo en un
pie de página del sitio. Si el producto es el reporte, un reporte que no
dice de dónde salieron sus datos contradice todo lo demás que el sistema
afirma sobre procedencia.
