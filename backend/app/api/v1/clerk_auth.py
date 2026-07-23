"""
Clerk JWT authentication — capa de auth de producción para Janus.

Reemplaza require_admin (shared secret) en todos los endpoints company-scoped.
Los admins de empresa se autentican con Clerk; el JWT trae org_id y org_role.

require_org_admin — para endpoints de HR/admin de empresa:
    Verifica JWT, comprueba org_role == "org:admin", retorna el objeto Company.
    Todos los queries downstream DEBEN filtrar por company.id.

require_super_admin — para ops internas de Janus (crear empresas, etc.):
    Acepta JWT Clerk con permiso "janus:super_admin" O el admin_api_key legacy.
    El path legacy se mantiene para bootstrapping hasta que todo migre a Clerk.

Verificación JWT:
    Clerk emite RS256 JWTs. La clave pública se obtiene del JWKS endpoint.
    Configurar JANUS_CLERK_JWKS_URL con la URL de tu Clerk Frontend API:
    https://<tu-frontend-api>.clerk.accounts.dev/.well-known/jwks.json
"""
from __future__ import annotations

import hmac
import logging
from typing import Any

import jwt
from fastapi import Depends, Header, HTTPException
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...db import get_db
from ...models.company import Company
from ...models.user import User

logger = logging.getLogger(__name__)

_BEARER_PREFIX = "Bearer "

# PyJWKClient instanciado una vez; gestiona el cache de JWKS internamente.
_jwks_client_instance: PyJWKClient | None = None


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client_instance
    if _jwks_client_instance is None:
        if not settings.clerk_jwks_url:
            raise RuntimeError(
                "JANUS_CLERK_JWKS_URL no está configurado. "
                "Agregar la URL del JWKS de tu Clerk Frontend API."
            )
        _jwks_client_instance = PyJWKClient(settings.clerk_jwks_url)
    return _jwks_client_instance


def _verify_jwt(authorization: str | None) -> dict[str, Any]:
    """
    Extrae y verifica un JWT de Clerk del header Authorization.
    Retorna el payload decodificado o levanta HTTPException.

    Nunca loguea el token ni el payload completo — solo el tipo de error.
    """
    if not authorization or not authorization.startswith(_BEARER_PREFIX):
        raise HTTPException(status_code=401, detail="Unauthorized")

    token = authorization[len(_BEARER_PREFIX):]
    try:
        client = _get_jwks_client()
        signing_key = client.get_signing_key_from_jwt(token)
        # Hardening opcional (P2): si JANUS_CLERK_ISSUER está configurado,
        # PyJWT valida el claim `iss` (fail-closed). Redundante mientras la
        # clave esté pineada al JWKS de un único Clerk; obligatorio si algún
        # día se acepta más de un emisor.
        decode_kwargs: dict[str, Any] = {}
        if settings.clerk_issuer:
            decode_kwargs["issuer"] = settings.clerk_issuer
        payload: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            options={
                "verify_exp": True,
                "verify_iss": bool(settings.clerk_issuer),
            },
            **decode_kwargs,
        )
        # azp (authorized party): el origen del frontend que pidió el token.
        # Mitiga tokens legítimos de Clerk emitidos para OTRA aplicación del
        # mismo tenant. Solo se valida si la lista está configurada.
        if settings.clerk_authorized_parties:
            azp = payload.get("azp")
            if azp not in settings.clerk_authorized_parties:
                logger.warning("Clerk JWT rejected: azp %r not authorized", azp)
                raise HTTPException(status_code=401, detail="Invalid token")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidIssuerError:
        logger.warning("Clerk JWT rejected: issuer mismatch")
        raise HTTPException(status_code=401, detail="Invalid token")
    except jwt.InvalidTokenError as exc:
        logger.warning("Clerk JWT validation failed: %s", type(exc).__name__)
        raise HTTPException(status_code=401, detail="Invalid token")


async def require_org_admin(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> Company:
    """
    Dependencia FastAPI: verifica JWT de Clerk y retorna la Company del llamante.

    Raises:
        401 — JWT ausente, expirado, o inválido
        403 — sin contexto de organización, rol insuficiente,
               o empresa no encontrada/inactiva
    """
    payload = _verify_jwt(authorization)

    org_id: str | None = payload.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Forbidden")

    org_role: str = payload.get("org_role", "")
    if org_role != "org:admin":
        raise HTTPException(status_code=403, detail="Forbidden")

    company = await db.scalar(
        select(Company).where(Company.clerk_org_id == org_id)
    )
    # status, not is_active: is_active is vestigial (see Company model) —
    # a company lands 'pending' on signup and stays gated until
    # `tools/admin.py approve`, or gets refused again after `suspend`.
    if company is None or company.status != "active":
        raise HTTPException(status_code=403, detail="Forbidden")

    return company


async def require_clerk_user(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Dependencia FastAPI: verifica JWT de Clerk (cualquier usuario autenticado)
    y retorna el objeto User de la base de datos.

    Diferencia con require_org_admin:
    - No exige org_role — cualquier miembro autenticado puede llamar.
    - Retorna User (no Company) — el endpoint opera sobre el propio perfil.

    Raises:
        401 — JWT ausente, expirado, o inválido
        403 — usuario no encontrado/inactivo, o la empresa no está 'active'

    Antes solo chequeaba user.is_active — un empleado de una empresa
    suspendida seguía pudiendo usar los endpoints self-service (/me) aunque
    el dashboard de su HR ya estuviera bloqueado por require_org_admin. Se
    agrega el mismo chequeo de status acá para que el gate sea consistente.
    """
    payload = _verify_jwt(authorization)

    clerk_user_id: str | None = payload.get("sub")
    if not clerk_user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    user = await db.scalar(
        select(User).where(User.clerk_user_id == clerk_user_id)
    )
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="Forbidden")

    company = await db.scalar(
        select(Company).where(Company.id == user.company_id)
    )
    if company is None or company.status != "active":
        raise HTTPException(status_code=403, detail="Forbidden")

    return user


async def require_super_admin(
    authorization: str | None = Header(default=None),
) -> None:
    """
    Dependencia FastAPI: verifica que el llamante sea super-admin de Janus.

    Acepta:
      a) JWT Clerk con permiso "janus:super_admin" en org_permissions.
      b) Bearer <admin_api_key> legacy (para bootstrapping y ops internas).

    El path (b) se depreca cuando las herramientas internas migren a Clerk.
    """
    if not authorization or not authorization.startswith(_BEARER_PREFIX):
        raise HTTPException(status_code=401, detail="Unauthorized")

    provided = authorization[len(_BEARER_PREFIX):]

    # Path legacy — admin API key
    if settings.admin_api_key and hmac.compare_digest(provided, settings.admin_api_key):
        return

    # Path Clerk — JWT con permiso janus:super_admin
    payload = _verify_jwt(authorization)
    permissions: list[str] = payload.get("org_permissions") or []
    if "janus:super_admin" not in permissions:
        raise HTTPException(status_code=403, detail="Forbidden")
