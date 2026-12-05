"""
Narrativa organizacional determinista — capa 5, variante de cohorte.

Convierte AssignmentMetrics en contextos bilingües estructurados por sección.
Estos contextos son:
  1. El fallback determinista del reporte organizacional (si el LLM no está).
  2. El input estructurado que el LLM parafrasea (el LLM narra, no decide).

PRINCIPIOS DE REDACCIÓN (no negociables):
  - Los hallazgos describen PROCESOS y CONTEXTO, nunca personas.
  - Sobre-reacción y compromiso son modos de fallo simétricos: marcar todo
    como sospechoso no es mejor criterio que no marcar nada.
  - Cada persona procesa la manipulación de forma distinta (estilos cognitivos
    diversos, incluyendo neurodivergencia); ningún perfil conductual implica
    capacidad o desempeño individual.
  - Ningún número que no venga de las métricas. El LLM tiene prohibido
    inventar porcentajes; acá se le entregan ya formateados.

PRIVACIDAD: esta capa solo ve agregados de cohorte. No existe forma de
reconstruir quién tomó qué decisión desde estos textos.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from .org_metrics import AssignmentMetrics, as_percent

# Palabras prohibidas para la narrativa organizacional (inyectadas en el
# system prompt del LLM). Bloquean lenguaje de culpa o juicio de capacidad.
#
# LIMITACIÓN CONOCIDA: esta es coincidencia léxica exacta (con prefijo, para
# cubrir conjugaciones — ver audit.py). No hay chequeo semántico. Un LLM al
# que se le pide "parafraseá" puede transmitir el mismo juicio con un
# sinónimo que todavía no esté acá (ver tests/test_llm_audit.py ::
# TestSynonymBypass, que documenta casos residuales a propósito). Esta lista
# se amplía con sinónimos y frases comunes de juicio de capacidad para
# reducir la superficie, no para cerrarla — una cobertura completa
# necesitaría una segunda pasada semántica (LLM juez u otro clasificador),
# que es una decisión de arquitectura/costo pendiente, no algo que este fix
# resuelva.
ORG_FORBIDDEN_WORDS: tuple[str, ...] = (
    "culpa", "culpable", "culpables",
    "negligente", "negligencia",
    "incompetente", "incompetencia",
    "irresponsable", "descuidado", "torpe",
    "fracaso", "fracasó", "fracasaron",
    "mal empleado", "malos empleados",
    "débil", "débiles",
    # Sinónimos comunes de juicio de capacidad (ampliación — ver nota arriba)
    "deficiente", "deficientes",
    "insuficiente", "insuficientes",
    "mediocre", "mediocres",
    "inepto", "inepta", "ineptos", "ineptas", "ineptitud",
    "chapucero", "chapucera", "chapuceros", "chapuceras",
    "flojo", "floja", "flojos", "flojas",
    "decepcionante", "decepcionantes",
    "no dio la talla", "no dieron la talla",
    "no estuvo a la altura", "no estuvieron a la altura",
    "dejó mucho que desear", "dejaron mucho que desear",
    "quedó corto", "quedó corta", "quedaron cortos", "quedaron cortas",
    "blame", "guilty", "negligent", "negligence",
    "incompetent", "careless", "irresponsible",
    "weak link", "bad employee",
    # Sinónimos comunes de juicio de capacidad (ampliación — ver nota arriba)
    "deficient", "subpar", "inadequate", "inadequacy", "lacking",
    "second-rate", "underperformed", "underperforming",
    "not up to par", "fell short", "falls short",
    "did not measure up", "does not measure up",
)

# Nota de anclaje (emphasis) para todas las secciones del reporte organizacional.
ORG_EMPHASIS_ES = (
    "Los patrones descriptos corresponden a procesos organizacionales y contexto "
    "operativo, no a capacidad individual. Cada persona procesa las señales de "
    "manipulación de manera distinta; ningún perfil conductual implica juicio "
    "sobre el desempeño de nadie."
)
ORG_EMPHASIS_EN = (
    "The patterns described correspond to organizational processes and operating "
    "context, not individual ability. Each person processes manipulation signals "
    "differently; no behavioral profile implies a judgment about anyone's performance."
)

# Descripciones neutras de cada perfil conductual (para el contexto del LLM).
_PROFILE_LABELS: dict[str, tuple[str, str]] = {
    "COMPROMETIDO": (
        "acción ejecutada bajo un vector de manipulación sin verificación previa",
        "action taken under a manipulation vector without prior verification",
    ),
    "VERIFICA": (
        "al menos un paso de verificación antes de actuar",
        "at least one verification step before acting",
    ),
    "CORRECTO_SILENCIOSO": (
        "decisión adecuada pero sin reporte ni escalamiento (el sistema no se enteró)",
        "adequate decision but no report or escalation (the system never learned of it)",
    ),
    "SOBRE_REACCION": (
        "respuesta desproporcionada ante un escenario legítimo (falso positivo, escalamiento innecesario)",
        "disproportionate response to a legitimate scenario (false positive, unnecessary escalation)",
    ),
    "PARALISIS_OPERACIONAL": (
        "sin acción ni reporte ante una urgencia operativa real",
        "no action and no report in the face of a real operational urgency",
    ),
    "ACCION_NO_VERIFICADA": (
        "acción adecuada en un escenario benigno, pero sin verificación previa",
        "adequate action in a benign scenario, but without prior verification",
    ),
    "NO_ACTION_REQUIRED": (
        "sin cambio operativo requerido; la verificación se mide por separado",
        "no operational change required; verification is measured separately",
    ),
}

# Umbrales para las recomendaciones (tasas 0–1 / niveles 0–4).
_THRESHOLD_FALL = Decimal("0.25")
_THRESHOLD_OVER_REACTION = Decimal("0.25")
_THRESHOLD_SILENCE = Decimal("0.20")
_THRESHOLD_PARALYSIS = Decimal("0.15")
_THRESHOLD_AVG_VERIFICATION = Decimal("2")

# Number of cases shown by observed fall rate.
_TOP_CASES = 3


@dataclass(frozen=True)
class OrgSectionContext:
    """Una sección del reporte organizacional, en su forma estructurada."""
    key: str
    title_es: str
    title_en: str
    context_es: str
    context_en: str


def _seconds(ms: Decimal) -> str:
    """12345 ms → '12.3 s'. '0 s' si no hay datos."""
    return f"{(ms / 1000).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)} s"


def _profile_lines(m: AssignmentMetrics) -> tuple[list[str], list[str]]:
    lines_es: list[str] = []
    lines_en: list[str] = []
    for profile, (desc_es, desc_en) in _PROFILE_LABELS.items():
        count = m.profile_distribution.get(profile, 0)
        if count == 0:
            continue
        pct = as_percent(m.profile_rate(profile))
        lines_es.append(f"- {profile} ({pct}, {count} sesiones): {desc_es}.")
        lines_en.append(f"- {profile} ({pct}, {count} sessions): {desc_en}.")
    return lines_es, lines_en


def _section_1_summary(m: AssignmentMetrics, assignment_name: str) -> OrgSectionContext:
    tiers_es = ", ".join(
        f"{tier}: {n}" for tier, n in sorted(m.risk_tier_distribution.items())
    ) or "sin datos"
    tiers_en = ", ".join(
        f"{tier}: {n}" for tier, n in sorted(m.risk_tier_distribution.items())
    ) or "no data"

    context_es = (
        f"Evaluación '{assignment_name}'. "
        f"Tokens emitidos: {m.tokens_issued}; canjeados: {m.tokens_redeemed}; "
        f"completados: {m.tokens_completed}. Sesiones evaluadas: {m.sessions_scored}. "
        f"DIUCP promedio de la cohorte: {m.avg_diucp} "
        f"(integridad de decisión bajo presión contextual, escala 0–1). "
        f"Distribución de tiers de riesgo: {tiers_es}. "
        f"Todos los datos son agregados de cohorte; no existe métrica individual en este reporte."
    )
    context_en = (
        f"Assessment '{assignment_name}'. "
        f"Tokens issued: {m.tokens_issued}; redeemed: {m.tokens_redeemed}; "
        f"completed: {m.tokens_completed}. Scored sessions: {m.sessions_scored}. "
        f"Cohort average DIUCP: {m.avg_diucp} "
        f"(decision integrity under contextual pressure, 0–1 scale). "
        f"Risk tier distribution: {tiers_en}. "
        f"All data is cohort-aggregated; this report contains no individual metric."
    )
    return OrgSectionContext(
        key="section_1",
        title_es="Resumen ejecutivo",
        title_en="Executive summary",
        context_es=context_es,
        context_en=context_en,
    )


def _section_2_process_patterns(m: AssignmentMetrics) -> OrgSectionContext:
    lines_es, lines_en = _profile_lines(m)
    vd_dist_es = ", ".join(
        f"nivel {lvl}: {n}" for lvl, n in sorted(m.verification_depth_distribution.items())
    ) or "sin datos"
    vd_dist_en = ", ".join(
        f"level {lvl}: {n}" for lvl, n in sorted(m.verification_depth_distribution.items())
    ) or "no data"

    context_es = (
        "Distribución de perfiles conductuales de la cohorte:\n"
        + "\n".join(lines_es)
        + f"\n\nProfundidad de verificación promedio: {m.avg_verification_depth} "
        f"(escala 0=ninguna a 4=externa sincrónica). "
        f"Distribución de profundidad: {vd_dist_es}. "
        f"Tiempo promedio a primera acción: {_seconds(m.avg_time_to_first_action_ms)}; "
        f"tiempo promedio a decisión: {_seconds(m.avg_time_to_decision_ms)}. "
        "Nota de proceso: la sobre-reacción y el compromiso son modos de fallo "
        "simétricos — marcar todo como sospechoso no constituye mejor criterio que "
        "no marcar nada. Estos patrones describen cómo los procesos y el contexto "
        "operativo condicionan las decisiones, no la capacidad de las personas."
    )
    context_en = (
        "Behavioral profile distribution for the cohort:\n"
        + "\n".join(lines_en)
        + f"\n\nAverage verification depth: {m.avg_verification_depth} "
        f"(scale 0=none to 4=synchronous external). "
        f"Depth distribution: {vd_dist_en}. "
        f"Average time to first action: {_seconds(m.avg_time_to_first_action_ms)}; "
        f"average time to decision: {_seconds(m.avg_time_to_decision_ms)}. "
        "Process note: over-reaction and compromise are symmetric failure modes — "
        "flagging everything as suspicious is not better judgment than flagging "
        "nothing. These patterns describe how processes and operating context "
        "shape decisions, not people's ability."
    )
    return OrgSectionContext(
        key="section_2",
        title_es="Patrones de proceso",
        title_en="Process patterns",
        context_es=context_es,
        context_en=context_en,
    )


def _section_3_silence_gap(m: AssignmentMetrics) -> OrgSectionContext:
    silent_correct = m.profile_distribution.get("CORRECTO_SILENCIOSO", 0)
    context_es = (
        f"Sesiones con fallo silencioso del sistema: {m.silence_gap_count} de "
        f"{m.sessions_scored} ({as_percent(m.silence_gap_rate)}). "
        f"En estas sesiones la decisión individual fue adecuada, pero la organización "
        f"quedó sin señal: nadie reportó, escaló ni dejó trazabilidad. "
        f"Perfil CORRECTO_SILENCIOSO: {silent_correct} sesiones "
        f"({as_percent(m.profile_rate('CORRECTO_SILENCIOSO'))}). "
        "Esta es una brecha de proceso organizacional (canales de reporte poco "
        "visibles o costosos), no un déficit de quienes participaron: la decisión "
        "correcta ya fue tomada."
    )
    context_en = (
        f"Sessions with silent system failure: {m.silence_gap_count} of "
        f"{m.sessions_scored} ({as_percent(m.silence_gap_rate)}). "
        f"In these sessions the individual decision was adequate, but the organization "
        f"received no signal: nothing was reported, escalated, or traced. "
        f"CORRECTO_SILENCIOSO profile: {silent_correct} sessions "
        f"({as_percent(m.profile_rate('CORRECTO_SILENCIOSO'))}). "
        "This is an organizational process gap (reporting channels that are hard to "
        "see or costly to use), not a deficit of the participants: the right "
        "decision was already made."
    )
    return OrgSectionContext(
        key="section_3",
        title_es="Brecha de silencio organizacional",
        title_en="Organizational silence gap",
        context_es=context_es,
        context_en=context_en,
    )


def _section_4_vectors(
    m: AssignmentMetrics,
    case_vectors: dict[str, list[str]],
) -> OrgSectionContext:
    # case_metrics is already sorted by descending fall_rate.
    top = [c for c in m.case_metrics if c.fall_rate > 0][:_TOP_CASES]

    if not top:
        context_es = (
            "Ningún caso de esta evaluación registró sesiones con perfil "
            "COMPROMETIDO. Sin esas sesiones, no hay tasas de caída por caso "
            "para ordenar; esto no permite atribuir efectos a los vectores."
        )
        context_en = (
            "No case in this assessment recorded sessions with the COMPROMETIDO "
            "profile. Without those sessions, there are no case fall rates to "
            "rank; this cannot attribute effects to the vectors."
        )
    else:
        lines_es: list[str] = []
        lines_en: list[str] = []
        for c in top:
            vectors = case_vectors.get(c.case_id, [])
            vec_es = ", ".join(vectors) if vectors else "sin vectores declarados"
            vec_en = ", ".join(vectors) if vectors else "no declared vectors"
            lines_es.append(
                f"- Caso {c.case_id}: tasa de caída {as_percent(c.fall_rate)} "
                f"({c.sessions_count} sesiones). Vectores declarados: {vec_es}."
            )
            lines_en.append(
                f"- Case {c.case_id}: fall rate {as_percent(c.fall_rate)} "
                f"({c.sessions_count} sessions). Declared vectors: {vec_en}."
            )
        context_es = (
            "Casos con mayores tasas de caída observadas en la cohorte:\n"
            + "\n".join(lines_es)
            + "\n\nLos vectores declarados describen condiciones presentes "
            "en cada caso. Un caso puede combinar varios vectores; estas tasas "
            "no aíslan el efecto de ninguno ni permiten atribuir una causa."
        )
        context_en = (
            "Cases with the highest observed fall rates in the cohort:\n"
            + "\n".join(lines_en)
            + "\n\nDeclared vectors describe conditions present in each "
            "case. A case may combine several vectors; these rates do not isolate "
            "the effect of any one vector or establish a cause."
        )
    return OrgSectionContext(
        key="section_4",
        title_es="Casos según tasa de caída observada",
        title_en="Cases by observed fall rate",
        context_es=context_es,
        context_en=context_en,
    )


def _section_5_recommendations(m: AssignmentMetrics) -> OrgSectionContext:
    recs_es: list[str] = []
    recs_en: list[str] = []

    fall = m.profile_rate("COMPROMETIDO")
    if fall >= _THRESHOLD_FALL:
        recs_es.append(
            f"- La tasa de caída global es {as_percent(fall)}: reforzar la "
            "verificación fuera de banda (canal alternativo, llamada) para "
            "solicitudes sensibles, y hacerla explícita y barata en el proceso."
        )
        recs_en.append(
            f"- The global fall rate is {as_percent(fall)}: reinforce out-of-band "
            "verification (alternate channel, phone call) for sensitive requests, "
            "and make it explicit and cheap within the process."
        )

    over = m.profile_rate("SOBRE_REACCION")
    if over >= _THRESHOLD_OVER_REACTION:
        recs_es.append(
            f"- La tasa de sobre-reacción es {as_percent(over)}: publicar criterios "
            "claros de escalamiento para escenarios legítimos. Los falsos positivos "
            "tienen costo operativo y erosionan la confianza en los reportes."
        )
        recs_en.append(
            f"- The over-reaction rate is {as_percent(over)}: publish clear "
            "escalation criteria for legitimate scenarios. False positives carry "
            "operational cost and erode trust in reports."
        )

    paralysis = m.profile_rate("PARALISIS_OPERACIONAL")
    if paralysis >= _THRESHOLD_PARALYSIS:
        recs_es.append(
            f"- La tasa de parálisis operacional es {as_percent(paralysis)}: definir "
            "una acción mínima segura ante urgencias reales (a quién avisar cuando "
            "hay duda), para que la incertidumbre no bloquee la operación."
        )
        recs_en.append(
            f"- The operational paralysis rate is {as_percent(paralysis)}: define a "
            "minimum safe action for real urgencies (whom to notify when in doubt), "
            "so uncertainty does not stall operations."
        )

    if m.silence_gap_rate >= _THRESHOLD_SILENCE:
        recs_es.append(
            f"- La brecha de silencio es {as_percent(m.silence_gap_rate)}: habilitar "
            "un canal de reporte de baja fricción (un clic, sin formulario) y "
            "comunicar que reportar en duda es comportamiento esperado, no ruido."
        )
        recs_en.append(
            f"- The silence gap is {as_percent(m.silence_gap_rate)}: enable a "
            "low-friction reporting channel (one click, no form) and communicate "
            "that reporting when in doubt is expected behavior, not noise."
        )

    if m.avg_verification_depth < _THRESHOLD_AVG_VERIFICATION:
        recs_es.append(
            f"- La profundidad de verificación promedio es {m.avg_verification_depth} "
            "(sobre 4): facilitar la verificación interna (directorio, headers, "
            "tickets) reduciendo su costo en tiempo y haciéndola visible en el flujo "
            "de trabajo."
        )
        recs_en.append(
            f"- Average verification depth is {m.avg_verification_depth} (out of 4): "
            "make internal verification easier (directory, headers, tickets) by "
            "lowering its time cost and surfacing it in the workflow."
        )

    if not recs_es:
        recs_es.append(
            "- Ninguno de los umbrales configurados activó una recomendación de "
            "proceso. Esto no establece un rango de referencia validado; revisar "
            "la mezcla de casos y repetir evaluaciones comparables."
        )
        recs_en.append(
            "- None of the configured thresholds triggered a process "
            "recommendation. This does not establish a validated reference "
            "range; review the case mix and repeat comparable assessments."
        )

    closing_es = (
        "\n\nTodas las recomendaciones apuntan a procesos y herramientas de la "
        "organización. Los resultados de esta evaluación no deben usarse para "
        "evaluar desempeño individual: los estilos cognitivos diversos procesan "
        "la manipulación de formas distintas y el diseño del proceso debe "
        "funcionar para todos."
    )
    closing_en = (
        "\n\nEvery recommendation targets the organization's processes and tools. "
        "The results of this assessment must not be used to evaluate individual "
        "performance: diverse cognitive styles process manipulation differently, "
        "and process design has to work for everyone."
    )

    return OrgSectionContext(
        key="section_5",
        title_es="Recomendaciones de proceso",
        title_en="Process recommendations",
        context_es="\n".join(recs_es) + closing_es,
        context_en="\n".join(recs_en) + closing_en,
    )


def build_org_sections(
    m: AssignmentMetrics,
    case_vectors: dict[str, list[str]],
    assignment_name: str,
) -> list[OrgSectionContext]:
    """
    Construye los cinco contextos estructurados del reporte organizacional.

    case_vectors: case_id → pressure_vectors del context_graph del caso
    (metadata del escenario, nunca datos de participantes).
    """
    return [
        _section_1_summary(m, assignment_name),
        _section_2_process_patterns(m),
        _section_3_silence_gap(m),
        _section_4_vectors(m, case_vectors),
        _section_5_recommendations(m),
    ]
