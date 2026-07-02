"""
Hash chain — integridad tamper-evident para logs append-only.

Cada registro incluye el hash del anterior (prev_hash) y su propio hash
(entry_hash = sha256 del payload canónico, que incluye prev_hash y seq).
Modificar, borrar o insertar un registro rompe la cadena de forma
verificable: el primer eslabón inválido delata el punto de manipulación.

Complementa (no reemplaza) a trace_hash: trace_hash prueba la integridad
de UNA sesión; la cadena prueba la integridad de la SECUENCIA de registros.

Diseño:
  - GENESIS_HASH ancla el primer eslabón de cada cadena.
  - El payload se serializa como JSON canónico (sort_keys, separadores
    compactos, sin escape ASCII) — el mismo bytes-in → mismo hash siempre.
  - verify_chain recomputa cada entry_hash y valida linkage + continuidad
    de seq. Retorna el primer eslabón inválido y el motivo.

Este módulo es puro: sin DB, sin I/O, sin estado.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

GENESIS_HASH = "0" * 64


def canonical_hash(payload: dict[str, Any]) -> str:
    """
    SHA-256 del payload como JSON canónico.

    El payload debe ser JSON-serializable. Los dicts anidados se ordenan
    por clave — el orden de inserción no afecta el hash.
    """
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class ChainLink:
    """Un eslabón ya almacenado, listo para verificar."""
    seq: int
    prev_hash: str
    entry_hash: str
    payload: dict[str, Any]  # payload SIN seq/prev_hash (se agregan al verificar)


@dataclass(frozen=True)
class ChainVerification:
    valid: bool
    length: int
    first_invalid_seq: int | None = None
    reason: str | None = None


def compute_entry_hash(seq: int, prev_hash: str, payload: dict[str, Any]) -> str:
    """Hash de un eslabón: payload + seq + prev_hash, canónico."""
    return canonical_hash({**payload, "seq": seq, "prev_hash": prev_hash})


def verify_chain(links: list[ChainLink], *, first_seq: int = 1) -> ChainVerification:
    """
    Verifica una cadena completa, ordenada por seq ascendente.

    Detecta:
      - contenido alterado (entry_hash no recomputa)
      - linkage roto (prev_hash no coincide con el entry_hash anterior)
      - eslabones borrados o insertados (discontinuidad de seq)
    """
    expected_prev = GENESIS_HASH
    expected_seq = first_seq

    for link in links:
        if link.seq != expected_seq:
            return ChainVerification(
                valid=False, length=len(links),
                first_invalid_seq=link.seq,
                reason=f"seq_discontinuity: esperado {expected_seq}, encontrado {link.seq}",
            )
        if link.prev_hash != expected_prev:
            return ChainVerification(
                valid=False, length=len(links),
                first_invalid_seq=link.seq,
                reason="broken_linkage: prev_hash no coincide con el eslabón anterior",
            )
        recomputed = compute_entry_hash(link.seq, link.prev_hash, link.payload)
        if recomputed != link.entry_hash:
            return ChainVerification(
                valid=False, length=len(links),
                first_invalid_seq=link.seq,
                reason="tampered_content: entry_hash no recomputa desde el contenido",
            )
        expected_prev = link.entry_hash
        expected_seq += 1

    return ChainVerification(valid=True, length=len(links))
