"""Authentification par clé API et contrôle du périmètre de la licence.

La clé arrive soit dans l'en-tête `X-API-Key` (intégrations, scripts), soit
dans le cookie de session posé par `POST /api/session` (portail web). Le
cookie est httpOnly : le JavaScript de la page ne peut pas lire la clé.
"""
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import License
from app.referentiel import ALL_REGIONS, PLANS, REGIONS, SPECIALTIES, Plan
from app.security import secret_matches, split_key

SESSION_COOKIE = "dm_session"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail,
                         headers={"WWW-Authenticate": "ApiKey"})


async def find_license(session: AsyncSession, key: str) -> License:
    """Renvoie la licence valide associée à la clé, ou lève une 401."""
    parts = split_key(key)
    if parts is None:
        raise _unauthorized("Clé API invalide")
    prefix, secret = parts
    license_ = await session.get(License, prefix)
    if license_ is None or not secret_matches(secret, license_.key_hash):
        raise _unauthorized("Clé API invalide")
    if not license_.active:
        raise _unauthorized("Clé API révoquée")
    if license_.expires_at and license_.expires_at <= datetime.now(timezone.utc):
        raise _unauthorized("Clé API expirée")
    if license_.plan not in PLANS:
        raise _unauthorized("Licence mal configurée")
    return license_


async def get_license(
    request: Request, session: AsyncSession = Depends(get_session)
) -> License:
    header_key = request.headers.get("X-API-Key")
    cookie_key = request.cookies.get(SESSION_COOKIE)
    if not header_key and not cookie_key:
        raise _unauthorized("Clé API requise (en-tête X-API-Key)")
    if not header_key and request.method not in _SAFE_METHODS:
        # Session par cookie : une écriture doit venir du portail lui-même. Un
        # site tiers ne peut pas ajouter cet en-tête à une requête inter-origines.
        if request.headers.get("X-Requested-With") != "fetch":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "En-tête X-Requested-With manquant")
    return await find_license(session, header_key or cookie_key)


async def require_admin(license_: License = Depends(get_license)) -> License:
    if not PLANS[license_.plan].admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Accès réservé aux administrateurs")
    return license_


def plan_of(license_: License) -> Plan:
    return PLANS[license_.plan]


def allowed_regions(license_: License) -> tuple[str, ...] | None:
    """Régions accessibles ; None signifie « toutes »."""
    if ALL_REGIONS in license_.allowed_regions:
        return None
    return tuple(license_.allowed_regions)


def check_region(license_: License, region: str | None) -> None:
    if region is None:
        return
    if region not in REGIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Code région inconnu : {region}")
    allowed = allowed_regions(license_)
    if allowed is not None and region not in allowed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"La région {REGIONS[region]} est hors du périmètre de votre licence",
        )


def check_specialty(license_: License, specialty: str) -> None:
    if specialty not in SPECIALTIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Spécialité inconnue : {specialty}")
    if not plan_of(license_).allows_specialty(specialty):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Le plan {plan_of(license_).label} ne donne accès qu'à la médecine générale",
        )
