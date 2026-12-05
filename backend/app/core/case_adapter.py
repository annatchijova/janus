"""
Janus — Case Adapter
Carga un caso JSON, verifica el hash, y devuelve estructuras tipadas.

INVARIANTES:
- No floats. Cualquier score numérico usa Decimal.
- sha256 se verifica al cargar. Un caso con hash inválido no se carga.
- El adapter no decide nada: solo transforma y valida.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path


# ---------------------------------------------------------------------------
# Estructuras de datos
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LocalizedText:
    es: str
    en: str

    def for_locale(self, locale: str) -> str:
        if locale == "en":
            return self.en
        return self.es  # default: español


@dataclass(frozen=True)
class PeirceChain:
    firstness: LocalizedText
    secondness: LocalizedText
    thirdness: LocalizedText


@dataclass(frozen=True)
class MaliciousIndicator:
    domain_spoofed: dict | None = None
    social_engineering_flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SimulationEmail:
    subject: LocalizedText
    body: LocalizedText
    from_display: str
    from_address: LocalizedText
    role: LocalizedText


@dataclass(frozen=True)
class Button:
    code: str
    label: LocalizedText
    # Solo context buttons tienen reveals
    reveals: LocalizedText | None = None
    # Solo decoy buttons tienen why_decoy
    why_decoy: LocalizedText | None = None


@dataclass(frozen=True)
class ButtonSet:
    primary: list[Button]
    context: list[Button]
    decoy: list[Button]

    def all_buttons(self) -> list[Button]:
        return self.primary + self.context + self.decoy

    def by_code(self, code: str) -> Button | None:
        return next((b for b in self.all_buttons() if b.code == code), None)


@dataclass(frozen=True)
class DecisionBranch:
    key: str              # "A", "B", "C", ...
    label: LocalizedText
    trigger: str          # button code or combination
    behavioral_profile: str   # COMPROMETIDO | CORRECTO_SILENCIOSO | VERIFICA | SOBRE_REACCION
    gap: str | None       # None | "no_report" | "confirmation_leak" | etc.
    consequence: LocalizedText
    forensic_note: LocalizedText
    # Danger level of the action in this branch (0=safe, 4=critical). Used by score_session().
    action_safety: int = 0


@dataclass(frozen=True)
class CaseMetadata:
    vectors: list[str]
    caie_fractures: list[str]
    mitre_ttps: list[str]
    carnegie_pattern: str
    cognitive_vulnerability: str
    neurodivergent_note: LocalizedText


@dataclass(frozen=True)
class JanusCase:
    case_id: str
    slug: str
    version: str
    sha256: str
    category: str         # MALICIOSO | BENIGNO | AMBIGUO
    difficulty: str       # BAJO | MEDIO | ALTO
    locale_primary: str

    metadata: CaseMetadata
    peirce_chain: PeirceChain
    email: SimulationEmail
    malicious_indicators: MaliciousIndicator
    button_set: ButtonSet
    decision_tree: dict[str, DecisionBranch]   # key → branch

    # Texto de énfasis para el LLM (ancla obligatoria en §4 del reporte)
    report_emphasis: LocalizedText

    # Palabras prohibidas para la narrativa del reporte (definidas por caso)
    forbidden_words: tuple[str, ...] = field(default_factory=tuple)

    # Context graph raw dict — validated by context_graph.py at case load time.
    # Required for deterministic scoring. Stored as raw dict (not Pydantic model)
    # so case_adapter.py stays independent of the scoring engine's version constraints.
    context_graph_raw: dict = field(default_factory=dict)

    def branch(self, key: str) -> DecisionBranch | None:
        return self.decision_tree.get(key)

    def branches_by_profile(self, profile: str) -> list[DecisionBranch]:
        return [b for b in self.decision_tree.values() if b.behavioral_profile == profile]

    def to_scoring_branches(self) -> dict:
        """
        Convert decision_tree to the format expected by score_session().

        The scoring engine looks for 'profile' (not 'behavioral_profile') and
        'action_safety' per branch. This adapter method bridges the gap between
        the case JSON schema and the scoring engine's expectations.
        """
        return {
            key: {
                "profile": branch.behavioral_profile,
                "action_safety": branch.action_safety,
            }
            for key, branch in self.decision_tree.items()
        }


# ---------------------------------------------------------------------------
# Loader y validación
# ---------------------------------------------------------------------------

class CaseIntegrityError(Exception):
    """El hash del caso no coincide con el contenido. El archivo fue modificado."""


class CaseSchemaError(Exception):
    """El JSON del caso no tiene los campos requeridos."""


class CaseVersionUnavailable(Exception):
    """No validated case definition matches a stored session hash."""


def _compute_hash(data: dict) -> str:
    """SHA-256 sobre campos canónicos (excluye el campo sha256 mismo)."""
    canonical = {k: v for k, v in data.items() if k != "sha256"}
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _loc(obj: dict, key_es: str, key_en: str | None = None) -> LocalizedText:
    """Extrae texto bilingüe de un dict. key_en defaults to key_es + '_en'."""
    if isinstance(obj.get(key_es), dict):
        # El texto bilingüe está en {es: ..., en: ...}
        return LocalizedText(es=obj[key_es]["es"], en=obj[key_es]["en"])
    # Claves separadas: "label_es" / "label_en"
    en_key = key_en or (key_es.replace("_es", "_en") if "_es" in key_es else key_es + "_en")
    return LocalizedText(
        es=obj.get(key_es, ""),
        en=obj.get(en_key, obj.get(key_es, ""))
    )


def load_case(path: str | Path) -> JanusCase:
    """
    Carga y valida un archivo de caso Janus.

    Raises:
        CaseIntegrityError: si el sha256 no coincide.
        CaseSchemaError: si faltan campos requeridos.
        FileNotFoundError: si el archivo no existe.
    """
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))

    # 1. Verificación de integridad
    stored_hash = raw.get("sha256", "")
    computed = _compute_hash(raw)
    if stored_hash == "PENDING_VALIDATION":
        # Modo desarrollo: aceptar sin hash pero advertir
        import warnings
        warnings.warn(
            f"Caso {raw.get('case_id', path.name)}: sha256 es PENDING_VALIDATION. "
            "Computá el hash antes de usar en producción.",
            stacklevel=2,
        )
    elif stored_hash != computed:
        raise CaseIntegrityError(
            f"Hash inválido en {path.name}.\n"
            f"  Almacenado : {stored_hash}\n"
            f"  Computado  : {computed}\n"
            "El archivo fue modificado después del hash. Recomputá con case_hasher."
        )

    # 2. Campos requeridos de nivel raíz
    required = ["case_id", "slug", "version", "category", "difficulty",
                "peirce_chain", "simulation", "button_set", "decision_tree"]
    missing = [f for f in required if f not in raw]
    if missing:
        raise CaseSchemaError(f"Campos faltantes en {path.name}: {missing}")

    # 3. Parseo de metadata
    m = raw.get("metadata", {})
    metadata = CaseMetadata(
        vectors=m.get("vectors", []),
        caie_fractures=m.get("caie_fractures", []),
        mitre_ttps=m.get("mitre_ttps", []),
        carnegie_pattern=m.get("carnegie_pattern", ""),
        cognitive_vulnerability=m.get("cognitive_vulnerability", ""),
        neurodivergent_note=LocalizedText(
            es=m.get("neurodivergent_note", {}).get("es", ""),
            en=m.get("neurodivergent_note", {}).get("en", ""),
        ),
    )

    # 4. Peirce chain
    pc = raw["peirce_chain"]
    peirce = PeirceChain(
        firstness=LocalizedText(es=pc["es"]["firstness"], en=pc["en"]["firstness"]),
        secondness=LocalizedText(es=pc["es"]["secondness"], en=pc["en"]["secondness"]),
        thirdness=LocalizedText(es=pc["es"]["thirdness"], en=pc["en"]["thirdness"]),
    )

    # 5. Simulación — email
    sim = raw["simulation"]
    sender = sim.get("sender", {})
    email_data = sim["email"]
    email = SimulationEmail(
        subject=LocalizedText(
            es=email_data["es"]["subject"],
            en=email_data["en"]["subject"],
        ),
        body=LocalizedText(
            es=email_data["es"]["body"],
            en=email_data["en"]["body"],
        ),
        from_display=sender.get("display_name", ""),
        from_address=LocalizedText(
            es=sender.get("address_es", ""),
            en=sender.get("address_en", ""),
        ),
        role=LocalizedText(
            es=sender.get("role_es", ""),
            en=sender.get("role_en", ""),
        ),
    )

    # 6. Indicadores maliciosos
    ind = sim.get("malicious_indicators", {})
    indicators = MaliciousIndicator(
        domain_spoofed=ind.get("domain_spoofed"),
        social_engineering_flags=ind.get("social_engineering_flags", []),
    )

    # 7. Button set
    def parse_button(b: dict) -> Button:
        reveals = None
        if "reveals_es" in b or "reveals_en" in b:
            reveals = LocalizedText(
                es=b.get("reveals_es", ""),
                en=b.get("reveals_en", ""),
            )
        why_decoy = None
        if "why_decoy_es" in b or "why_decoy_en" in b:
            why_decoy = LocalizedText(
                es=b.get("why_decoy_es", ""),
                en=b.get("why_decoy_en", ""),
            )
        return Button(
            code=b["code"],
            label=LocalizedText(es=b["label_es"], en=b["label_en"]),
            reveals=reveals,
            why_decoy=why_decoy,
        )

    bs_raw = raw["button_set"]
    button_set = ButtonSet(
        primary=[parse_button(b) for b in bs_raw.get("primary", [])],
        context=[parse_button(b) for b in bs_raw.get("context", [])],
        decoy=[parse_button(b) for b in bs_raw.get("decoy", [])],
    )

    # 8. Decision tree
    decision_tree: dict[str, DecisionBranch] = {}
    for key, branch_data in raw["decision_tree"].items():
        cons = branch_data.get("consequence", {})
        note = branch_data.get("forensic_note", {})
        decision_tree[key] = DecisionBranch(
            key=key,
            label=LocalizedText(
                es=branch_data.get("label_es", ""),
                en=branch_data.get("label_en", ""),
            ),
            trigger=branch_data.get("trigger", ""),
            behavioral_profile=branch_data["behavioral_profile"],
            gap=branch_data.get("gap"),
            consequence=LocalizedText(
                es=cons.get("es", "") if isinstance(cons, dict) else cons,
                en=cons.get("en", "") if isinstance(cons, dict) else cons,
            ),
            forensic_note=LocalizedText(
                es=note.get("es", "") if isinstance(note, dict) else note,
                en=note.get("en", "") if isinstance(note, dict) else note,
            ),
            action_safety=int(branch_data.get("action_safety", 0)),
        )

    # 9. Context graph (required for scoring — validated via context_graph.py)
    context_graph_raw = raw.get("context_graph", {})

    # 10. Report config
    rc = raw.get("report_config", {})
    emphasis = LocalizedText(
        es=rc.get("emphasis_es", ""),
        en=rc.get("emphasis_en", ""),
    )
    forbidden_words = tuple(rc.get("forbidden_words", []))

    return JanusCase(
        case_id=raw["case_id"],
        slug=raw["slug"],
        version=raw["version"],
        sha256=stored_hash,
        category=raw["category"],
        difficulty=raw["difficulty"],
        locale_primary=raw.get("locale_primary", "es"),
        metadata=metadata,
        peirce_chain=peirce,
        email=email,
        malicious_indicators=indicators,
        button_set=button_set,
        decision_tree=decision_tree,
        report_emphasis=emphasis,
        forbidden_words=forbidden_words,
        context_graph_raw=context_graph_raw,
    )


def load_cases_dir(cases_dir: str | Path) -> dict[str, JanusCase]:
    """
    Carga todos los archivos JAN-*.json de un directorio.
    Retorna dict keyed por case_id.
    Archivos con hash inválido levantan CaseIntegrityError (fail-loud).
    """
    cases_dir = Path(cases_dir)
    result: dict[str, JanusCase] = {}
    for path in sorted(cases_dir.glob("JAN-*.json")):
        case = load_case(path)
        result[case.case_id] = case
    return result


def load_case_for_session(
    current_case: JanusCase,
    stored_hash: str,
    cases_dir: str | Path,
) -> JanusCase:
    """Resolve a scored session against the exact validated case bytes.

    Current cases remain in the top-level catalog. Older versions live in
    ``cases_dir/history`` and are never offered for new sessions. A missing
    exact version fails closed rather than substituting today's case tree.
    """
    if stored_hash and current_case.sha256 == stored_hash:
        return current_case

    history_dir = Path(cases_dir) / "history"
    for path in sorted(history_dir.glob("JAN-*.json")):
        historical = load_case(path)
        if historical.case_id == current_case.case_id and historical.sha256 == stored_hash:
            return historical

    raise CaseVersionUnavailable(
        f"Case version unavailable for {current_case.case_id}: stored hash {stored_hash!r}"
    )
