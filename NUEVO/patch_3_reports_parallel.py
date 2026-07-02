# PATCH 3/3 — app/api/v1/reports.py
#
# Dos cambios, en orden:
#
# ─── CAMBIO A ────────────────────────────────────────────────────────────────
#
# Reemplazar la función _generate_narrative (líneas ~66-89) por la versión async.
#
# ANTES:
#
#   def _generate_narrative(
#       section_key: str,
#       context_es: str,
#       context_en: str,
#       forbidden_words: tuple[str, ...] = (),
#       emphasis_es: str = "",
#       emphasis_en: str = "",
#   ) -> tuple[str, str]:
#       """..."""
#       return generate_narrative(
#           section_key, context_es, context_en,
#           forbidden_words=forbidden_words,
#           emphasis_es=emphasis_es,
#           emphasis_en=emphasis_en,
#       )
#
# DESPUÉS:

async def _generate_narrative(
    section_key: str,
    context_es: str,
    context_en: str,
    forbidden_words: tuple[str, ...] = (),
    emphasis_es: str = "",
    emphasis_en: str = "",
) -> tuple[str, str]:
    """
    Delegación async al dispatcher.
    generate_narrative es ahora async — await necesario.
    """
    return await generate_narrative(
        section_key, context_es, context_en,
        forbidden_words=forbidden_words,
        emphasis_es=emphasis_es,
        emphasis_en=emphasis_en,
    )


# ─── CAMBIO B ────────────────────────────────────────────────────────────────
#
# Dentro de generate_session_report(), reemplazar el bloque que genera
# sections 2-4 (el for loop sobre section_titles, líneas ~297-305).
#
# ANTES:
#
#   for idx, (title_es, title_en) in enumerate(section_titles):
#       slot_findings = section_slots[idx]
#       if slot_findings:
#           body_es = "\n\n".join(m[0] for m in slot_findings)
#           body_en = "\n\n".join(m[1] for m in slot_findings)
#       else:
#           body_es = "Sin hallazgos adicionales en este eje."
#           body_en = "No additional findings on this axis."
#       sections[f"section_{idx + 2}"] = _finding_to_section(title_es, title_en, body_es, body_en)
#
# DESPUÉS:
#
# (Reemplaza el for loop + elimina _finding_to_section, que ya no se usa)

    # ── Secciones 2-4: generadas en paralelo ──────────────────────────────
    # Construir los inputs primero (sync, determinista).
    section_inputs: list[tuple[str, str, str, str]] = []
    for idx, (title_es, title_en) in enumerate(section_titles):
        slot_findings = section_slots[idx]
        if slot_findings:
            body_es = "\n\n".join(m[0] for m in slot_findings)
            body_en = "\n\n".join(m[1] for m in slot_findings)
        else:
            body_es = "Sin hallazgos adicionales en este eje."
            body_en = "No additional findings on this axis."
        section_inputs.append((title_es, title_en, body_es, body_en))

    # Disparar las N llamadas a Gemini en paralelo.
    # asyncio.gather las ejecuta concurrentemente — tiempo total ≈ max(t_i),
    # no Σ(t_i). Con 3 secciones y Gemini Flash: ~4s en lugar de ~12s.
    async def _build_section(
        title_es: str, title_en: str, body_es: str, body_en: str
    ) -> ReportSection:
        content_es, content_en = await _generate_narrative(
            section_key=title_es,
            context_es=body_es,
            context_en=body_en,
            forbidden_words=_report_policy_fw,
            emphasis_es=_report_policy_es,
            emphasis_en=_report_policy_en,
        )
        return ReportSection(
            title_es=title_es,
            title_en=title_en,
            content_es=content_es,
            content_en=content_en,
        )

    section_results: list[ReportSection] = list(
        await asyncio.gather(*[_build_section(*args) for args in section_inputs])
    )

    for idx, section in enumerate(section_results):
        sections[f"section_{idx + 2}"] = section

# ─── NOTA FINAL ──────────────────────────────────────────────────────────────
#
# Agregar "import asyncio" al bloque de imports del archivo si no está.
# _finding_to_section ya no se usa — se puede eliminar.
#
# El contrato de reports.py no cambia para ningún test:
#   - El endpoint sigue siendo async def generate_session_report(...)
#   - El response model (ReportResponse) es idéntico
#   - La lógica de scoring y state machine no fue tocada
