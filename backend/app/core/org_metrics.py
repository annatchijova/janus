"""
Métricas agregadas de un assignment — tipos puros, sin DB ni FastAPI.

Estos dataclasses son el contrato entre la capa de agregación SQL
(api/v1/assignment_metrics.py) y sus dos consumidores:
  - GET /assignments/{id}/insights   → dashboard numérico
  - GET /assignments/{id}/org-report → reporte organizacional narrado

PRIVACIDAD: ningún campo identifica a un participante. No hay token_id,
user_id, ni nada derivable a una persona. Todo es conteo o promedio de cohorte.

CONTRATO DE TIPOS: promedios y tasas son Decimal (nunca float); conteos son int.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP


def rate(numerator: int, denominator: int) -> Decimal:
    """Tasa como Decimal 0.0000–1.0000. Retorna 0 si el denominador es 0."""
    if denominator == 0:
        return Decimal("0")
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


def as_percent(value: Decimal) -> str:
    """Formatea una tasa Decimal como porcentaje legible: 0.4231 → '42.3%'."""
    return f"{(value * 100).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


@dataclass(frozen=True)
class CaseMetrics:
    """Agregados de un caso dentro del assignment. Solo conteos de cohorte."""
    case_id: str
    sessions_count: int
    profile_distribution: dict[str, int]
    avg_diucp: Decimal
    fall_rate: Decimal            # COMPROMETIDO / sesiones del caso
    over_reaction_rate: Decimal   # SOBRE_REACCION / sesiones del caso
    silence_gap_count: int
    silence_gap_rate: Decimal


@dataclass(frozen=True)
class AssignmentMetrics:
    """
    Superset de métricas de un assignment.

    Si cohort_meets_minimum es False, solo los contadores de participación
    son significativos; el resto queda en cero/vacío (guardia de privacidad).
    """
    # Participación
    tokens_issued: int
    tokens_redeemed: int
    tokens_completed: int
    sessions_scored: int

    # Guardia de privacidad — cohorte chica
    cohort_meets_minimum: bool
    cohort_min_size: int

    # Guardia de privacidad — intersección con otra cohorte de la misma
    # empresa (core/cohort_privacy.py). Si True, el resto de los campos
    # queda vacío/cero igual que con cohort_meets_minimum=False, aunque
    # sessions_scored SÍ haya alcanzado el mínimo.
    privacy_hold: bool = False
    privacy_hold_reason: str | None = None

    # Sesiones con el branch indecidible (branch_ambiguity no nulo): dos ramas
    # describen la conducta por igual, así que el caso no la distingue. Quedan
    # FUERA de sessions_scored y por lo tanto de todo denominador. Se reportan
    # acá porque una exclusión silenciosa es indistinguible de no haber
    # recibido la sesión: quien lee la tasa tiene que poder ver cuántas se
    # dejaron afuera y por qué. Ver core/branch_resolution.py.
    sessions_excluded_ambiguous: int = 0

    # Distribuciones globales
    profile_distribution: dict[str, int] = field(default_factory=dict)
    risk_tier_distribution: dict[str, int] = field(default_factory=dict)
    verification_depth_distribution: dict[int, int] = field(default_factory=dict)

    # Promedios de ejes DIUCP
    avg_diucp: Decimal = Decimal("0")
    avg_verification_depth: Decimal = Decimal("0")
    avg_action_safety: Decimal = Decimal("0")
    avg_context_sensitivity: Decimal = Decimal("0")
    avg_path_entropy: Decimal = Decimal("0")

    # Tiempos (ms; 0 si no hay datos)
    avg_time_to_first_action_ms: Decimal = Decimal("0")
    avg_time_to_decision_ms: Decimal = Decimal("0")

    # Brecha de silencio organizacional
    silence_gap_count: int = 0
    silence_gap_rate: Decimal = Decimal("0")

    # Desglose por caso (ordenado por fall_rate desc)
    case_metrics: list[CaseMetrics] = field(default_factory=list)

    def profile_rate(self, profile: str) -> Decimal:
        """Tasa de un perfil conductual sobre el total de sesiones scored.

        El denominador excluye las sesiones de branch indecidible: asignarles
        un perfil sería elegir una rama por el orden de las claves en un JSON.
        """
        return rate(self.profile_distribution.get(profile, 0), self.sessions_scored)

    @property
    def sessions_submitted(self) -> int:
        """Sesiones recibidas y puntuables más las excluidas por ambigüedad."""
        return self.sessions_scored + self.sessions_excluded_ambiguous
