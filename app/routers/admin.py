"""Administration des licences (plan `admin` uniquement).

La clé complète n'apparaît que dans la réponse à une création ou à une
rotation. Les listes ne montrent que le préfixe.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_admin
from app.database import get_session
from app.models import AuditLog, License
from app.referentiel import ALL_REGIONS, PLANS, REGIONS
from app.security import generate_key

router = APIRouter(prefix="/api/admin", tags=["administration"])

# Après une rotation, l'ancienne clé reste valable le temps de la remplacer.
ROTATION_GRACE = timedelta(hours=24)


def _valid_regions(regions: list[str]) -> list[str]:
    unknown = [r for r in regions if r != ALL_REGIONS and r not in REGIONS]
    if unknown:
        raise ValueError(f"Code région inconnu : {', '.join(unknown)}")
    return [ALL_REGIONS] if ALL_REGIONS in regions else sorted(set(regions))


def _valid_plan(plan: str) -> str:
    if plan not in PLANS:
        raise ValueError(f"Plan inconnu : {plan}")
    return plan


class LicenseCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    plan: str
    allowed_regions: list[str] = Field(min_length=1)
    contact_email: EmailStr | None = None
    expires_at: datetime | None = None

    @field_validator("plan")
    @classmethod
    def check_plan(cls, v: str) -> str:
        return _valid_plan(v)

    @field_validator("allowed_regions")
    @classmethod
    def check_regions(cls, v: list[str]) -> list[str]:
        return _valid_regions(v)


class LicenseUpdate(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=200)
    plan: str | None = None
    allowed_regions: list[str] | None = Field(None, min_length=1)
    contact_email: EmailStr | None = None
    expires_at: datetime | None = None

    @field_validator("plan")
    @classmethod
    def check_plan(cls, v: str | None) -> str | None:
        return v if v is None else _valid_plan(v)

    @field_validator("allowed_regions")
    @classmethod
    def check_regions(cls, v: list[str] | None) -> list[str] | None:
        return v if v is None else _valid_regions(v)


class LicenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key_prefix: str
    label: str
    plan: str
    allowed_regions: list[str]
    contact_email: str | None
    active: bool
    created_at: datetime
    expires_at: datetime | None
    rotated_from: str | None


class LicenseSecretOut(BaseModel):
    """Seule réponse qui contient la clé complète."""
    api_key: str
    license: LicenseOut


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    at: datetime
    actor: str
    action: str
    target: str | None
    details: str | None


def _audit(session: AsyncSession, actor: License, action: str, target: str, details: str = "") -> None:
    session.add(AuditLog(actor=actor.key_prefix, action=action, target=target,
                         details=details[:500] or None))


async def _get_or_404(session: AsyncSession, key_prefix: str) -> License:
    license_ = await session.get(License, key_prefix)
    if license_ is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Licence introuvable")
    return license_


async def _other_active_admins(session: AsyncSession, excluded: str) -> int:
    return await session.scalar(
        select(func.count()).select_from(License).where(
            License.plan == "admin", License.active, License.key_prefix != excluded,
        )
    )


@router.get("/licenses", response_model=list[LicenseOut])
async def list_licenses(
    _: License = Depends(require_admin), session: AsyncSession = Depends(get_session)
):
    return (await session.scalars(select(License).order_by(License.created_at.desc()))).all()


@router.post("/licenses", response_model=LicenseSecretOut, status_code=201)
async def create_license(
    payload: LicenseCreate,
    admin: License = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    api_key, prefix, key_hash = generate_key()
    license_ = License(key_prefix=prefix, key_hash=key_hash, **payload.model_dump())
    session.add(license_)
    _audit(session, admin, "create", prefix,
           f"plan={payload.plan} régions={','.join(payload.allowed_regions)}")
    await session.commit()
    await session.refresh(license_)
    return {"api_key": api_key, "license": license_}


@router.patch("/licenses/{key_prefix}", response_model=LicenseOut)
async def update_license(
    key_prefix: str,
    payload: LicenseUpdate,
    admin: License = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    license_ = await _get_or_404(session, key_prefix)
    changes = payload.model_dump(exclude_unset=True)
    if (license_.plan == "admin" and changes.get("plan", "admin") != "admin"
            and license_.active and not await _other_active_admins(session, key_prefix)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Impossible de rétrograder le dernier administrateur")
    for field, value in changes.items():
        setattr(license_, field, value)
    _audit(session, admin, "update", key_prefix, ", ".join(f"{k}={v}" for k, v in changes.items()))
    await session.commit()
    await session.refresh(license_)
    return license_


@router.post("/licenses/{key_prefix}/rotate", response_model=LicenseSecretOut, status_code=201)
async def rotate_license(
    key_prefix: str,
    admin: License = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    """Émet une nouvelle clé. L'ancienne expire au bout de 24 h."""
    old = await _get_or_404(session, key_prefix)
    if not old.active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cette licence est révoquée")

    api_key, prefix, key_hash = generate_key()
    new = License(
        key_prefix=prefix, key_hash=key_hash, label=old.label, plan=old.plan,
        allowed_regions=list(old.allowed_regions), contact_email=old.contact_email,
        expires_at=old.expires_at, rotated_from=old.key_prefix,
    )
    session.add(new)
    grace_end = datetime.now(timezone.utc) + ROTATION_GRACE
    if old.expires_at is None or old.expires_at > grace_end:
        old.expires_at = grace_end
    _audit(session, admin, "rotate", key_prefix, f"nouvelle clé {prefix}")
    await session.commit()
    await session.refresh(new)
    return {"api_key": api_key, "license": new}


@router.delete("/licenses/{key_prefix}", status_code=204)
async def revoke_license(
    key_prefix: str,
    admin: License = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    """Désactive la licence, avec effet immédiat. La ligne est conservée pour l'audit."""
    license_ = await _get_or_404(session, key_prefix)
    if (license_.plan == "admin" and license_.active
            and not await _other_active_admins(session, key_prefix)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Impossible de révoquer le dernier administrateur")
    license_.active = False
    _audit(session, admin, "revoke", key_prefix)
    await session.commit()


@router.get("/audit", response_model=list[AuditOut])
async def audit_log(
    limit: int = Query(100, ge=1, le=500),
    _: License = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    return (await session.scalars(
        select(AuditLog).order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(limit)
    )).all()
