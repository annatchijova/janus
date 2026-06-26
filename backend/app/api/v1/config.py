"""
GET /api/v1/config

Returns the current engine configuration — the scoring parameters that are
active right now. This is the operator-facing counterpart to config_hash.

Without this endpoint, config_hash in sessions and bundles is opaque: you can
verify that "the config at scoring time matches the current config" but you
cannot see *what* those parameters are without reading source code.

CONTRACT
========
- Always 200. Never touches the DB.
- Returns DEFAULT_CONFIG.to_audit_dict() + engine_version from DIUCP_SPEC_VERSION.
- config_hash here must equal the config_hash stored in sessions scored with
  the current engine. If it doesn't, parameters changed after those sessions.
- No auth required — these are non-secret operational parameters.
- No floats. All Decimal values serialized as strings.
"""
from __future__ import annotations

from fastapi import APIRouter

from ...core.diucp_config import DEFAULT_CONFIG
from ...core.schema_version import DIUCP_SPEC_VERSION
from .schemas import ConfigResponse

router = APIRouter(tags=["config"])


@router.get("/config", response_model=ConfigResponse)
async def get_config() -> ConfigResponse:
    """
    Return the active engine configuration.

    config_hash is the SHA-256 fingerprint of all scoring parameters.
    Compare it against session.config_hash to verify parameter stability.
    """
    audit = DEFAULT_CONFIG.to_audit_dict()
    return ConfigResponse(
        engine_version=DIUCP_SPEC_VERSION,
        config_version=audit["config_version"],
        config_hash=audit["config_hash"],
        weights=audit["weights"],
        risk_tier_thresholds=audit["risk_tier_thresholds"],
        noise_model=audit["noise_model"],
        consistency_model=audit["consistency_model"],
    )
