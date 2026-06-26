#!/usr/bin/env python3
"""
Janus — Case Hasher (herramienta de autoría de casos)

Computa y estampa el sha256 canónico de un caso JAN-*.json. El hash es el mismo
que case_adapter.load_case() verifica al cargar: se reutiliza _compute_hash del
adapter como única fuente de verdad (sin duplicar el algoritmo) y se revalida el
resultado con load_case() para cerrar el loop.

El hash canónico ignora el campo "sha256" y usa json.dumps(sort_keys=True), así
que reescribir el archivo con otro orden o indentación no lo invalida.

Uso (desde la raíz del repo):

    # Estampar el hash en uno o más casos (in place):
    python scripts/hash_case.py cases/JAN-006_falsa_correlacion.json

    # Estampar todos los casos del directorio por defecto (cases/):
    python scripts/hash_case.py

    # Solo verificar, sin modificar (exit 1 si algún hash no coincide). Útil en CI:
    python scripts/hash_case.py --check

Invariantes que valida:
    - No floats en el JSON (mismo criterio que tests/test_case_adapter.py).
    - El archivo carga con load_case() tras estampar (hash + schema + integridad).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# El script vive en scripts/; agregar la raíz del repo al path para importar backend.*
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.case_adapter import (  # noqa: E402
    CaseIntegrityError,
    CaseSchemaError,
    _compute_hash,
    load_case,
)

DEFAULT_CASES_DIR = REPO_ROOT / "cases"


def _find_floats(obj, path: str = "root") -> list[str]:
    """Devuelve las rutas de cualquier float en el JSON. Janus prohíbe floats."""
    hits: list[str] = []
    if isinstance(obj, float):
        hits.append(f"{path} = {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(_find_floats(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_find_floats(v, f"{path}[{i}]"))
    return hits


def _resolve_targets(paths: list[str]) -> list[Path]:
    if paths:
        return [Path(p) for p in paths]
    if not DEFAULT_CASES_DIR.exists():
        sys.exit(f"No existe el directorio de casos por defecto: {DEFAULT_CASES_DIR}")
    return sorted(DEFAULT_CASES_DIR.glob("JAN-*.json"))


def process(path: Path, *, check_only: bool) -> bool:
    """
    Devuelve True si el archivo está OK (hash correcto / estampado sin problemas),
    False si hubo un error o un mismatch en modo --check.
    """
    if not path.exists():
        print(f"  ERROR  {path}: no existe")
        return False

    raw = json.loads(path.read_text(encoding="utf-8"))

    floats = _find_floats(raw)
    if floats:
        print(f"  ERROR  {path.name}: floats prohibidos en el JSON:")
        for hit in floats:
            print(f"           {hit}")
        return False

    stored = raw.get("sha256", "")
    computed = _compute_hash(raw)

    if check_only:
        if stored == computed:
            print(f"  OK     {path.name}: {computed}")
            return True
        print(f"  FALLA  {path.name}:")
        print(f"           almacenado: {stored}")
        print(f"           computado : {computed}")
        return False

    # Modo estampar
    if stored == computed:
        print(f"  =      {path.name}: ya correcto ({computed})")
        return True

    raw["sha256"] = computed
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Cerrar el loop: el loader real debe aceptar el archivo recién estampado.
    try:
        load_case(path)
    except (CaseIntegrityError, CaseSchemaError) as exc:
        print(f"  ERROR  {path.name}: estampado pero load_case() falló: {exc}")
        return False

    prev = stored or "(vacío)"
    print(f"  ESTAMP {path.name}: {prev} -> {computed}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Computa y estampa el sha256 canónico de casos Janus.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Archivos de caso. Sin argumentos: procesa cases/JAN-*.json.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Solo verificar, sin modificar. Exit 1 si algún hash no coincide.",
    )
    args = parser.parse_args()

    targets = _resolve_targets(args.paths)
    if not targets:
        print("No hay casos para procesar.")
        return 0

    verb = "Verificando" if args.check else "Estampando"
    print(f"{verb} {len(targets)} caso(s):")

    results = [process(p, check_only=args.check) for p in targets]
    failed = results.count(False)

    if failed:
        print(f"\n{failed} con problemas.")
        return 1
    print(f"\n{len(results)} OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
