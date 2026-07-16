# Auditoría UI/UX — hallazgos y estado

Fecha: 2026-07-16 · Rama: `claude/ui-ux-improvements-seyeup`
Alcance: `frontend/src/**` (auditoría completa de los 11 componentes + tokens + i18n).
Verificación: typecheck + build + E2E con Playwright sobre `vite preview` con API
mockeada (17 checks: flujo demo con reveals, error+retry, `?lang=en`, dashboard HR,
tendencias, admin). Paleta del dashboard validada para CVD con
`dataviz/validate_palette.js`.

## Corregidos en esta rama

| # | Severidad | Hallazgo | Fix |
|---|---|---|---|
| B1 | **Alta (funcional)** | El backend envía `reveals` (la información que se obtiene al verificar) en los botones CTX de `GET /cases/{id}` y `GET /surface/{id}`, pero el frontend la descartaba. El mecanismo central del producto —"verificar se recompensa con la respuesta" (README §2, casos ambiguos)— no existía en la UI: verificar solo pintaba un checkmark. | `ButtonSet` muestra la nota revelada bajo el botón tras el clic (`.janus-reveal`); `TokenFlow` deja de filtrar el campo; tipo `ContextButtonDef` en `api/types.ts`. |
| B2 | Alta | `TokenGenerateButton.generate()` tenía `try/finally` sin `catch`: si el POST de tokens fallaba, la promesa quedaba sin manejar y el admin no veía ningún error (el botón simplemente "no hacía nada"). | `catch` + mensaje de error visible con `role="alert"` + reintento. |
| B3 | Media (UX) | En `TrendPanel` la flecha codificaba "mejora/empeora", no dirección numérica: DIUCP podía subir 0.61→0.72 mostrando "↓". Detectado mirando el render en la verificación E2E. | La flecha ahora sigue la dirección del número; el color (verde/rojo) codifica la valoración. Leyenda actualizada ES/EN. |
| B4 | Media (a11y) | La pareja ámbar `#92400E` / rojo `#991B1B` de las barras de distribución es casi indistinguible (ΔE 2.9 deutan, 6.7 visión normal — falla el validador de paleta). VERIFICA verde vs COMPROMETIDO rojo también fallaba en deutan (ΔE 4.0). | Marcas de gráfico re-escalonadas a `#15803D`/`#D97706` (todas las parejas pasan; par en banda 6–8 cubierto con gaps de 2px entre segmentos + leyenda). Los textos conservan los tonos oscuros (contraste 4.5:1). |
| B5 | Media | `OrgReportPanel.reportAsMarkdown` omitía la `privacy_note` en la exportación EN (solo la incluía en ES). | Incluida en ambos idiomas. |
| B6 | Media (a11y) | `outline: none` en los inputs del admin eliminaba el indicador de foco; ningún botón tenía `:focus-visible`. | Clases `.janus-input`/`.janus-btn` + anillo de foco global en `tokens.ts`. |
| B7 | Media | Errores de clipboard sin manejar (`copyReport`, `copyAll`): en contexto no seguro o permiso denegado → unhandled rejection sin feedback. | `catch` con mensaje y alternativa (descarga .md / copia manual). |
| B8 | Media (i18n) | `AssignmentFlow` estaba hardcodeado en español: con el toggle EN el panel admin no cambiaba. | Extraído a `useI18n()` (claves `admin.*` en `es.json`/`en.json`); fecha con locale correspondiente. |
| B9 | Baja | `ReportView` ordenaba secciones con sort lexicográfico: con ≥10 secciones `section_10` quedaría antes que `section_2` (latente; hoy hay 5). | Orden numérico. |
| B10 | Baja (UX) | Estados de carga eran un "…" sin texto ni semántica, y las pantallas de error no ofrecían reintento (SimulationView, TokenFlow, HRDashboard, TrendPanel, OrgReportPanel, AssignmentList). | `LoadingScreen`/`ErrorScreen` compartidos (`components/common/Status.tsx`): spinner + texto + `role="status"`/`role="alert"` + botón reintentar. |
| B11 | Baja | `?lang=en` se aplicaba en un `useEffect` tras el primer render → primer paint en español (parpadeo). `<html lang>` quedaba fijo en `es` al togglear. | Locale fijado en `main.tsx` antes del render; `setLocale` sincroniza `document.documentElement.lang`. |
| B12 | Baja | Hint del formulario decía "Seleccioná al menos 3" pero la validación (frontend y backend) exige ≥1. | Textos alineados ("al menos uno, recomendado 3+"). |
| B13 | Baja | Inputs numéricos sin clamp: se podía enviar `count=0` o valores fuera de min/max (p.ej. borrar el campo → 0). | Clamp en `onBlur` (1–500 / 1–365 / 1–10000), escritura libre mientras se tipea. |
| B14 | Baja (UX) | Toggle de idioma flotante casi ilegible sobre el header navy (borde `rgba(0,0,0,0.12)` y texto gris sobre `#1B3A6B`). | Fondo translúcido claro legible sobre ambos fondos + `aria-label`. |
| B15 | Baja | En `TrendPanel`, si la evaluación inmediata anterior no tenía cohorte válida, la fila actual perdía las flechas (comparaba solo con `points[i-1]`). | Compara contra la última evaluación anterior **con** cohorte válida. |
| B16 | Cosmética | `DemoResultView` usaba `var(--rpt-bg)` (blanco) como fondo de página: tarjeta blanca sobre fondo blanco. Fila del silence-gap y acciones del admin sin `flex-wrap` (desborde en móvil). Barra apilada con `Math.round` por segmento (los anchos podían no sumar 100%). | Fondo `#FAFAFA`; `flexWrap`; anchos por `flexGrow` exacto. |

## Corregidos tras la pasada de code-review (multi-agente)

| # | Severidad | Hallazgo | Fix |
|---|---|---|---|
| R1 | Alta | Reintentar tras un fallo de **envío** recargaba/reiniciaba el caso: se descartaban todos los eventos registrados (hovers, verificaciones, decisión) y el participante rehacía el caso con conocimiento previo → telemetría corrupta (offsets mínimos, verificación "gratis"). | `SimulationView` y `TokenFlow` distinguen `submit_error` de error de carga: el reintento re-POSTea la **misma** sesión con los eventos originales. |
| R2 | Alta | En el flujo token, reintentar un fallo al cargar el **reporte** recargaba la página: `lastSessionId` (ref en memoria) se pierde y el flujo cae en la pantalla "done" — el reporte quedaba inaccesible para siempre. | `ParticipantReportView` reintenta el fetch del reporte en la misma sesión, sin recargar. |
| R3 | Media | El fix del export EN (B5) incrustaba la `privacy_note` en **español** dentro del informe inglés: el JSON del backend siempre la devuelve en ES (solo el PDF la localiza). | Backend: campo aditivo `privacy_note_en` en `OrgReportResponse` (compatible; `privacy_note` intacto). Frontend: usa la nota del idioma activo en export y footer, con fallback a ES. |
| R4 | Media (a11y) | El botón CTX verificado usaba `disabled`: expulsa el foco del teclado (volver a tabular desde el inicio tras cada verificación) y la nota revelada montada con `role="status"` + contenido inicial no la anuncian los lectores de pantalla. | `aria-disabled` (los handlers ya ignoran clics repetidos, sin eventos duplicados), `aria-describedby` del botón → nota revelada, CSS de hover/cursor ajustado. |
| R5 | Media (a11y) | La valencia de las flechas de tendencia quedaba solo en color verde/rojo — precisamente el par indistinguible con daltonismo rojo-verde. | `title` + `aria-label` con "mejora/empeora/sin cambio" (ES/EN) en cada flecha; la dirección numérica ya es textual. |
| R6 | Baja (a11y) | El spinner seguía girando (solo más lento) bajo `prefers-reduced-motion`, inconsistente con `.janus-fade` que sí se desactiva. | `animation: none`; el texto acompañante comunica el estado. |
| R7 | Baja | Inputs numéricos controlados con `Number(e.target.value)`: vaciar el campo lo re-renderizaba a "0" al instante (imposible borrar para tipear). Y el clamp de `onBlur` convertía un campo vaciado en el mínimo sin aviso. | Estado `number \| ""` (se puede vaciar mientras se tipea), clamp al perder foco y al usar el valor (el POST siempre manda un número válido). |
| R8 | Baja | `alert()` para fallos de portapapeles (intrusivo, sin contexto); `DemoResultView` con `#FAFAFA` hardcodeado rompía el single-source-of-truth de tokens. | Feedback inline con `role="alert"`; nuevo token `--rpt-page`. |

## Segunda pasada de code-review — limpieza (reuse/simplificación/altitud)

Dos finders adicionales (reuse+simplificación+eficiencia; altitud+convenciones)
sobre el diff de las dos tandas anteriores. No encontraron bugs — solo
duplicación introducida por los propios fixes. Aplicado lo que reducía código
real sin forzar abstracciones para casos que en realidad son distintos:

| # | Hallazgo | Fix |
|---|---|---|
| C1 | El patrón "fetch al montar + contador de intento para reintentar" se implementó 3 veces por separado (`HRDashboard`, `TrendPanel`'s `TokenFlow`→`ParticipantReportView`). | Extraído a `hooks/useAsyncData.ts`, usado en `HRDashboard` y `ParticipantReportView`. **`SimulationView` queda aparte a propósito**: su efecto de carga hace más que fetch+setState (reinicia telemetría, empuja `EMAIL_OPEN`, calcula `startedAt`) — forzarlo en el hook genérico habría sido la abstracción prematura que se pidió evitar, no una simplificación. |
| C2 | `AssignmentFlow`: el patrón de input numérico controlado (`number \| ""` + clamp en blur) estaba copiado 3 veces en el mismo archivo (`count`, `expiresDays`, `maxTokens`). | Extraído a `useClampedNumber(initial, lo, hi)` dentro del mismo archivo (no amerita un módulo aparte para un solo consumidor). |
| C3 | `TrendPanel`: el botón "Reintentar" duplicaba verbatim el objeto de estilos del botón "Ver tendencia". | Extraído a `const btnLoad`. |
| C4 | `App.tsx`: `readParams()` seguía parseando `lang` pero ya no se usaba (el locale inicial se aplica en `main.tsx` antes del primer render, desde esta misma rama) — quedaba como una segunda fuente de verdad muerta. | Eliminado del tipo de retorno y del cuerpo de `readParams()`. |

Descartado (riesgo/beneficio no lo justifica, documentado por si se retoma):

- Unificar `submit_error`/`submitSession` entre `SimulationView` y `TokenFlow`:
  son 2 call sites con payloads y auth distintos (`user_id` vs cookie); forzar
  un hook común ahora sería la abstracción prematura para 2 casos, no una
  simplificación real.
- Los estados de carga "inline" de `OrgReportPanel`/`TrendPanel`/`AssignmentList`
  no reusan `LoadingScreen` (que asume página completa, `minHeight: 100vh`).
  Darle una variante inline es un cambio con superficie visual propia — se
  deja para una pasada de UI dedicada, no como limpieza de bajo riesgo.
- Consolidar `btnPrimary`/`btnSecondary` locales de `AssignmentFlow` con las
  clases `.janus-start-btn`/`.janus-act-btn`: son paletas visuales distintas
  (formulario de admin vs. simulación); forzarlas a compartir clase arriesga
  una regresión visual para un ahorro cosmético.

Verificado: typecheck + build + los mismos 21 checks E2E (ahora ejercitando
`useAsyncData` vía HRDashboard/TrendPanel y `useClampedNumber` vía AssignmentFlow).

## Documentados — NO corregidos (decidir antes de tocar)

### P0 · El participante nunca puede ver su reporte (preexistente en `main`, backend)

Cadena confirmada leyendo el backend:

1. `POST /sim/sessions` del **último** caso setea `token.completed_at` en la misma
   transacción (`sim_sessions.py:367`).
2. El frontend llama a continuación `GET /sim/next` para decidir la fase → su
   dependencia `get_sim_token` devuelve **403** si `completed_at` no es NULL
   (`sim_auth.py:95`). El participante ve un error en vez de la fase de reporte.
3. Aunque el frontend saltase el `/sim/next`, `GET /sim/sessions/{id}/report`
   usa la misma dependencia → también 403. Y `POST /sim/auth` rechaza tokens
   completados (`sim_auth.py:167`) → recargar tampoco ayuda: **bucle de Forbidden**.

Es decir: la fase `reporting` del TokenFlow es código muerto en producción — el
reporte individual (pilar del producto: "solo el empleado ve su reporte") es
inaccesible. No hay tests que fijen esta política (no existe `test_api_sim_*`).

**Propuesta** (decisión de política de auth, por eso no se tocó en esta rama):
una dependencia `get_sim_token_allow_completed` (idéntica, sin el check de
`completed_at`) para los endpoints de **solo lectura** del participante
(`GET /sim/next`, `GET /sim/sessions/{id}/report`) y para `POST /sim/auth`
(re-canje de token completado = solo lectura del reporte). La ventana de acceso
queda acotada por `expires_at`, que ya se valida. `POST /sim/sessions` y
`GET /surface/*` mantienen el check estricto (no se pueden re-hacer casos).
Añadir tests del flujo completo al implementarlo.

| # | Área | Hallazgo | Nota |
|---|---|---|---|
| P1 | Telemetría | `HOVER_BODY` solo se emite con `mouseenter`: en dispositivos táctiles nunca se dispara. Si el scoring interpreta la ausencia de hover como señal (implicit actions), los participantes de móvil quedan sesgados. | Decisión de producto/motor, no de UI: ¿emitir un evento equivalente en touch (primer `touchstart`/scroll del body) o marcar el canal del dispositivo en la sesión? |
| P2 | Producto | El orden de los botones de acción es determinista: siempre `primary` y luego `decoy`. El comentario del código dice "no se telegrafía cuál es correcto", pero un participante que repite casos puede aprender el patrón posicional. | Aleatorizar rompería la reproducibilidad forense salvo que se use un shuffle sembrado por `session_id` y se registre el orden en los eventos. Requiere decisión + soporte del motor. |
| P3 | Seguridad/UX | El `admin_key` viaja en la URL (`?key=`) en admin y dashboard, y se incrusta en el href "Ver dashboard". Queda en historial del navegador, logs de proxy y `Referer` si algún día hay enlaces externos. | Ya anotado como deuda en el código (`localStorage` mencionado en el docstring de HRDashboard pero no implementado). Migrar a header tras un form de login de admin, o al menos `sessionStorage` + limpieza de la URL con `history.replaceState`. |
| P4 | Admin | `AVAILABLE_CASES` sigue hardcodeado en el formulario (los labels solo en español); ya está marcado "v2: cargar desde GET /api/v1/cases". | Al cargarlo del backend, los labels bilingües salen gratis (`title.es/en` del caso). |
| P5 | UX | El flujo demo pierde el estado con un refresh accidental durante la simulación (no hay persistencia de `phase`/eventos). En el flujo token esto está bien resuelto (cookie + `/sim/next`). | Probablemente aceptable para una demo; documentado por si se convierte en flujo real. |
| P6 | A11y | Las tablas del dashboard no tienen `<caption>`/`scope="col"`, y el reveal usa `role="status"` (se anuncia una vez). Mejorable en una pasada de a11y dedicada con lector de pantalla real. | Deuda menor; el resto de la semántica (roles, labels, focus) quedó cubierta en esta rama. |

## Cómo re-ejecutar la verificación

```bash
cd frontend && npm run build && npx vite preview --port 4173 &
node <scratchpad>/verify_ui.mjs   # Playwright + API mockeada, 17 checks
```

El guion vive en el scratchpad de la sesión; si se quiere versionar, moverlo a
`frontend/e2e/` con `@playwright/test` como devDependency.
