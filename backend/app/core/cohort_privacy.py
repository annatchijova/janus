"""
Guardia de intersección entre cohortes.

`cohort_min_size` (assignment_metrics.py) protege UNA query aislada: sin
métricas si `sessions_scored < cohort_min_size`. No dice nada sobre DOS
releases relacionados: si un assignment expone la cohorte completa de un
equipo y otro expone la misma cohorte menos una persona, restar ambos
agregados de-anonimiza a esa persona — aunque los dos, por separado,
cumplan el mínimo. Es el ataque clásico de diferenciación sobre
estadísticas agregadas (ver tests/test_cohort_intersection_privacy.py).

Esta capa es query-auditing mínimo, no anonimato diferencial real (no hay
ruido ni presupuesto de privacidad): bloquea el caso concreto donde dos
releases YA publicados para la misma empresa permitirían aislar a un
grupo de menos de `cohort_min_size` personas por resta.

LIMITACIÓN CONOCIDA (no cubierta acá): la MISMA cohorte creciendo con el
tiempo (ver una y otra vez el reporte de un assignment a medida que se
suman participantes) también revela, por diferencia entre dos vistas
sucesivas, el perfil del último en sumarse. Bloquear eso rompe el caso de
uso legítimo de un dashboard que se actualiza — requeriría differential
privacy real (ruido calibrado), fuera de alcance de este fix. Por eso el
chequeo compara solo contra OTROS assignments, nunca contra el propio.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OverlapCheck:
    blocked: bool
    conflicting_assignment_id: str | None = None
    overlap_diff_size: int | None = None


def check_cohort_overlap(
    new_session_ids: set[str],
    previous_releases: list[tuple[str, set[str]]],
    cohort_min_size: int,
) -> OverlapCheck:
    """
    new_session_ids: sesiones que compondrían el release que se está por hacer.
    previous_releases: [(assignment_id, session_ids), ...] de OTROS assignments
        ya liberados para la MISMA empresa (el llamador excluye el propio
        assignment_id antes de pasarlos acá).
    cohort_min_size: mismo umbral que la guardia de cohorte mínima.

    Bloquea si la diferencia simétrica con alguna liberación previa es
    no vacía y menor que cohort_min_size: liberar `new_session_ids` en esas
    condiciones dejaría a un grupo de 1..cohort_min_size-1 personas
    identificable por resta contra un reporte ya visto por HR.

    Diferencia vacía (mismo assignment re-consultado, o dos assignments
    con cohortes idénticas) no bloquea — no hay resta que revele nada nuevo.
    Diferencia >= cohort_min_size tampoco bloquea — el grupo diferencial ya
    es, en sí mismo, una cohorte suficientemente grande.
    """
    for assignment_id, prior_ids in previous_releases:
        diff = new_session_ids.symmetric_difference(prior_ids)
        if 0 < len(diff) < cohort_min_size:
            return OverlapCheck(
                blocked=True,
                conflicting_assignment_id=assignment_id,
                overlap_diff_size=len(diff),
            )
    return OverlapCheck(blocked=False)
