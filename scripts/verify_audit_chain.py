#!/usr/bin/env python3
"""
verify_audit_chain.py — Verificador externo del hash chain de auditoría de Janus.

Standalone, SOLO stdlib. No requiere instalar Janus ni acceso a la DB — opera
sobre el JSON exportado por `GET /api/v1/audit/export`. Verificación
independiente: si el backend está comprometido, esta verificación externa
detecta la manipulación de todos modos (a diferencia de GET /audit/integrity,
que corre dentro del propio backend).

Recomputa cada entry_hash desde el contenido y valida:
  - continuidad de seq (borrado/inserción de eslabones)
  - linkage (prev_hash coincide con el entry_hash anterior)
  - contenido (entry_hash recomputa desde el payload)
  - HMAC (entry_hmac recomputa) — solo si se provee la clave

La canonicalización se replica acá a propósito (mismo patrón que el verificador
de VIGÍA): un verificador independiente no debe importar código de la app.

Uso:
    python3 verify_audit_chain.py export.json
    python3 verify_audit_chain.py export.json --hmac-key-hex <hex>
    python3 verify_audit_chain.py export.json --hmac-key-file /ruta/clave
    JANUS_HMAC_KEY=<hex> python3 verify_audit_chain.py export.json
    echo $?   # 0=VERIFIED  1=BROKEN  2=NO_CHAIN
"""
from __future__ import annotations

import argparse
import hashlib
import hmac as _hmac
import json
import os
import sys
from pathlib import Path

GENESIS_HASH = "0" * 64


def _canonical_hash(payload: dict) -> str:
    """SHA-256 del payload como JSON canónico — idéntico a core/hash_chain.py."""
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _compute_entry_hash(seq: int, prev_hash: str, payload: dict) -> str:
    return _canonical_hash({**payload, "seq": seq, "prev_hash": prev_hash})


def _compute_entry_hmac(key: bytes, entry_hash: str) -> str:
    return _hmac.new(key, entry_hash.encode(), "sha256").hexdigest()


def _resolve_key(args) -> bytes | None:
    if args.hmac_key_hex:
        return bytes.fromhex(args.hmac_key_hex)
    if args.hmac_key_file:
        return Path(args.hmac_key_file).read_bytes().strip()
    key_hex = os.getenv("JANUS_HMAC_KEY", "").strip()
    if key_hex:
        try:
            return bytes.fromhex(key_hex)
        except ValueError:
            pass
    key_file = os.getenv("JANUS_HMAC_KEY_FILE", "").strip()
    if key_file and Path(key_file).is_file():
        return Path(key_file).read_bytes().strip()
    return None


def verify(export_path: str, args) -> int:
    try:
        data = json.loads(Path(export_path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    records = data.get("records", [])
    chain_key = data.get("chain_key", "?")
    print(f"Chain    : {data.get('chain', '?')}")
    print(f"Chain key: {chain_key}")
    print(f"Records  : {len(records)}")
    if not records:
        print("Cadena vacía (nada que verificar).")
        return 2

    hmac_key = _resolve_key(args)
    print(f"HMAC     : {'verificando (clave provista)' if hmac_key else 'no (sin clave)'}")
    print()

    ok = True
    expected_seq = records[0].get("seq", 1)
    if expected_seq == 1:
        expected_prev = GENESIS_HASH
    else:
        # Segmento paginado (GET /audit/export?from_seq=N): el linkage del
        # primer eslabón apunta a la página anterior, que no está en este
        # archivo. Se ancla en su prev_hash declarado — el contenido del
        # segmento sigue verificándose por completo (entry_hash recomputa
        # sobre seq+prev_hash+payload). Para verificación de la cadena
        # ENTERA, comparar este prev_hash con el entry_hash final de la
        # página anterior, o concatenar las páginas en un solo archivo.
        expected_prev = records[0].get("prev_hash", "")
        print(
            f"  [NOTE] Segmento desde seq={expected_seq}: el linkage con la "
            f"página anterior no es verificable en esta corrida. Comparar "
            f"prev_hash={expected_prev[:16]}... con el entry_hash final de "
            f"la página previa."
        )

    for rec in records:
        seq = rec.get("seq")
        prev_hash = rec.get("prev_hash", "")
        entry_hash = rec.get("entry_hash", "")
        payload = rec.get("payload", {})
        errors = []

        if seq != expected_seq:
            errors.append(f"seq_discontinuity: esperado {expected_seq}, encontrado {seq}")
            expected_seq = seq if isinstance(seq, int) else expected_seq
        if prev_hash != expected_prev:
            errors.append("broken_linkage: prev_hash no coincide con el anterior")
        recomputed = _compute_entry_hash(seq, prev_hash, payload)
        if recomputed != entry_hash:
            errors.append(
                f"tampered_content: entry_hash no recomputa "
                f"({recomputed[:16]}... != {(entry_hash or '(vacío)')[:16]}...)"
            )
        if hmac_key is not None:
            stored = rec.get("entry_hmac")
            if not stored:
                errors.append("hmac_failure: entry_hmac ausente (clave provista)")
            elif not _hmac.compare_digest(stored, _compute_entry_hmac(hmac_key, entry_hash)):
                errors.append("hmac_failure: entry_hmac no recomputa — cadena recomputada sin la clave")

        if errors:
            ok = False
            print(f"  [FAIL] seq={seq}")
            for e in errors:
                print(f"         {e}")
        else:
            print(f"  [OK  ] seq={seq} | {entry_hash[:16]}...")

        expected_prev = entry_hash
        expected_seq = (seq + 1) if isinstance(seq, int) else expected_seq

    if hmac_key is None:
        print(
            "\n  [NOTE] Sin clave HMAC: verificada estructura y contenido, pero "
            "una cadena íntegramente recomputada por un atacante con acceso de "
            "escritura no es detectable sin clave. Pasar --hmac-key-hex/"
            "--hmac-key-file o JANUS_HMAC_KEY para verificación keyed."
        )

    print(f"\nResult: {'CHAIN VERIFIED' if ok else 'CHAIN BROKEN'} ({len(records)} records)")
    return 0 if ok else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Verifica el hash chain de auditoría de Janus (stdlib only)"
    )
    p.add_argument("export", help="Ruta al JSON de GET /api/v1/audit/export")
    p.add_argument("--hmac-key-hex", default="", help="Clave HMAC en hex")
    p.add_argument("--hmac-key-file", default="", help="Archivo con la clave HMAC (bytes crudos)")
    args = p.parse_args()
    sys.exit(verify(args.export, args))
