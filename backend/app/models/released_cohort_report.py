"""
ReleasedCohortReport — última cohorte de sesiones que se le mostró a HR por
assignment, usada para bloquear ataques de intersección entre cohortes
(ver core/cohort_privacy.py).

cohort_min_size (guardia existente) protege una query aislada: no hay
narrativa/métricas si sessions_scored < cohort_min_size. Pero no dice nada
sobre DOS releases relacionados de la misma empresa — si un assignment
expone la cohorte completa y otro expone la misma cohorte menos una
persona, restar ambos agregados de-anonimiza a esa persona aunque los dos
individualmente cumplan el mínimo.

Una fila por assignment (UNIQUE en assignment_id): guarda el conjunto de
session_ids que component la última cohorte efectivamente mostrada. Antes
de liberar una cohorte nueva para una empresa, se compara contra las filas
de OTROS assignments de la misma empresa — si la diferencia simétrica es
chica (pero no vacía), se bloquea el release.

No resuelve el caso de una MISMA cohorte creciendo con el tiempo (ver nota
en core/cohort_privacy.py) — eso es una limitación conocida y documentada,
no cubierta por este mecanismo.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ReleasedCohortReport(Base):
    __tablename__ = "released_cohort_reports"
    __table_args__ = (
        UniqueConstraint("assignment_id", name="uq_released_cohort_reports_assignment_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False, index=True
    )
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assignments.id"), nullable=False
    )
    # Session UUIDs (como texto) que componían la cohorte en el último
    # release exitoso. Es lo único que necesita el chequeo de solapamiento
    # — no hay token_id, user_id, ni ningún otro dato individual acá.
    session_ids: Mapped[list[str]] = mapped_column(ARRAY(String(36)), nullable=False)
    released_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
