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
import hmac as _hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64

# Variables de entorno para la clave HMAC (anclaje keyed).
_HMAC_KEY_ENV = "JANUS_HMAC_KEY"           # hex
_HMAC_KEY_FILE_ENV = "JANUS_HMAC_KEY_FILE"  # ruta a bytes crudos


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


def compute_entry_hmac(key: bytes, entry_hash: str) -> str:
    """
    HMAC-SHA256 del entry_hash. Capa keyed del diseño dual.

    entry_hash (sin clave) permite verificación independiente por terceros;
    entry_hmac (con clave) detecta al atacante interno con acceso de escritura
    a la DB que recomputa toda la cadena — SHA-256 puro es recomputable en
    milisegundos, HMAC no sin la clave.
    """
    return _hmac.new(key, entry_hash.encode(), "sha256").hexdigest()


def resolve_hmac_key() -> bytes | None:
    """
    Resuelve la clave HMAC del entorno (JANUS_HMAC_KEY hex, o
    JANUS_HMAC_KEY_FILE con bytes crudos). None si no hay clave configurada.

    NO genera clave efímera: una cadena firmada con clave irrecuperable es
    indistinguible de una manipulada. Sin clave, la cadena opera en modo
    hash-only (documentado, no error).
    """
    key_hex = os.getenv(_HMAC_KEY_ENV, "").strip()
    if key_hex:
        try:
            return bytes.fromhex(key_hex)
        except ValueError:
            pass
    key_file = os.getenv(_HMAC_KEY_FILE_ENV, "").strip()
    if key_file:
        p = Path(key_file)
        if p.is_file():
            return p.read_bytes().strip()
    return None


@dataclass(frozen=True)
class ChainLink:
    """Un eslabón ya almacenado, listo para verificar."""
    seq: int
    prev_hash: str
    entry_hash: str
    payload: dict[str, Any]  # payload SIN seq/prev_hash (se agregan al verificar)
    entry_hmac: str | None = None


@dataclass(frozen=True)
class ChainError:
    """Un eslabón inválido: su seq, la categoría del fallo y el detalle."""
    seq: int
    kind: str      # seq_discontinuity | broken_linkage | tampered_content
    detail: str


@dataclass(frozen=True)
class ChainVerification:
    valid: bool
    length: int
    # Compat: first_invalid_seq/reason apuntan al PRIMER eslabón inválido —
    # los consumidores existentes (audit_api) siguen funcionando igual.
    first_invalid_seq: int | None = None
    reason: str | None = None
    # Mapa COMPLETO del daño: todos los eslabones inválidos, no solo el primero.
    # Para un log forense, ver todas las manipulaciones importa más que la
    # primera. Vacío ⇔ valid=True.
    errors: tuple[ChainError, ...] = ()


def compute_entry_hash(seq: int, prev_hash: str, payload: dict[str, Any]) -> str:
    """Hash de un eslabón: payload + seq + prev_hash, canónico."""
    return canonical_hash({**payload, "seq": seq, "prev_hash": prev_hash})


def verify_chain(
    links: list[ChainLink], *, first_seq: int = 1, hmac_key: bytes | None = None,
) -> ChainVerification:
    """
    Verifica una cadena completa, ordenada por seq ascendente.

    Detecta y ACUMULA todos los fallos (no se detiene en el primero):
      - contenido alterado (entry_hash no recomputa)
      - linkage roto (prev_hash no coincide con el entry_hash anterior)
      - eslabones borrados o insertados (discontinuidad de seq)
      - hmac inválido/ausente (solo si se pasa hmac_key)

    Con hmac_key, un atacante que recompute toda la cadena tras alterar un
    eslabón queda detectado: los entry_hash serían consistentes pero los
    entry_hmac no recomputan sin la clave.

    first_invalid_seq/reason quedan fijados al primer eslabón inválido para
    compatibilidad; errors contiene el mapa completo.
    """
    errors: list[ChainError] = []
    expected_prev = GENESIS_HASH
    expected_seq = first_seq

    for link in links:
        if link.seq != expected_seq:
            errors.append(ChainError(
                seq=link.seq, kind="seq_discontinuity",
                detail=f"seq_discontinuity: esperado {expected_seq}, encontrado {link.seq}",
            ))
            # Resincronizar para seguir verificando el resto de la cadena.
            expected_seq = link.seq
        if link.prev_hash != expected_prev:
            errors.append(ChainError(
                seq=link.seq, kind="broken_linkage",
                detail="broken_linkage: prev_hash no coincide con el eslabón anterior",
            ))
        recomputed = compute_entry_hash(link.seq, link.prev_hash, link.payload)
        if recomputed != link.entry_hash:
            errors.append(ChainError(
                seq=link.seq, kind="tampered_content",
                detail="tampered_content: entry_hash no recomputa desde el contenido",
            ))
        if hmac_key is not None:
            if not link.entry_hmac:
                errors.append(ChainError(
                    seq=link.seq, kind="hmac_failure",
                    detail="hmac_failure: entry_hmac ausente (eslabón sin clave)",
                ))
            elif not _hmac.compare_digest(
                link.entry_hmac, compute_entry_hmac(hmac_key, link.entry_hash)
            ):
                errors.append(ChainError(
                    seq=link.seq, kind="hmac_failure",
                    detail="hmac_failure: entry_hmac no recomputa — cadena recomputada sin la clave",
                ))
        expected_prev = link.entry_hash
        expected_seq = link.seq + 1

    if errors:
        return ChainVerification(
            valid=False, length=len(links),
            first_invalid_seq=errors[0].seq,
            reason=errors[0].detail,
            errors=tuple(errors),
        )
    return ChainVerification(valid=True, length=len(links))
