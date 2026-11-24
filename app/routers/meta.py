"""État du service, session du portail et description de la licence courante."""
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import SESSION_COOKIE, allowed_regions, find_license, get_license, plan_of
from app.config import get_settings
from app.database import get_session
from app.models import DataSource, License
from app.referentiel import REGIONS, SPECIALTIES

router = APIRouter(prefix="/api")


def _region_list(license_: License) -> list[dict]:
    allowed = allowed_regions(license_)
    codes = REGIONS if allowed is None else [c for c in allowed if c in REGIONS]
    return [{"code": c, "label": REGIONS[c]} for c in codes]


def _describe(license_: License) -> dict:
    plan = plan_of(license_)
    return {
        "label": license_.label,
        "plan": plan.slug,
        "plan_label": plan.label,
        "is_admin": plan.admin,
        "expires_at": license_.expires_at,
        "regions": _region_list(license_),
        "features": {
            "modes": list(plan.modes),
            "projection": plan.projection,
            "exports": plan.exports,
            "history": plan.history,
        },
        "specialties": [
            {"slug": s.slug, "label": s.label, "has_apl": s.has_apl}
            for s in SPECIALTIES.values()
            if plan.allows_specialty(s.slug)
        ],
    }


@router.get("/health", tags=["service"])
async def health(session: AsyncSession = Depends(get_session)):
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/sources", tags=["service"])
async def sources(_: License = Depends(get_license), session: AsyncSession = Depends(get_session)):
    """Fraîcheur des données : dernier import réussi de chaque source."""
    rows = await session.scalars(select(DataSource).order_by(DataSource.name))
    return [
        {"name": r.name, "imported_at": r.imported_at, "source_date": r.source_date,
         "rows": r.rows, "details": r.details}
        for r in rows
    ]


@router.get("/me", tags=["licence"])
async def me(license_: License = Depends(get_license)):
    """Périmètre et fonctionnalités de la licence courante."""
    return _describe(license_)


class SessionIn(BaseModel):
    api_key: str


@router.post("/session", tags=["licence"])
async def open_session(
    payload: SessionIn, response: Response, session: AsyncSession = Depends(get_session)
):
    """Ouvre une session web : vérifie la clé et la place dans un cookie httpOnly."""
    license_ = await find_license(session, payload.api_key.strip())
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE, payload.api_key.strip(),
        max_age=settings.session_ttl_hours * 3600,
        httponly=True, secure=settings.cookie_secure, samesite="strict", path="/api",
    )
    return _describe(license_)


@router.delete("/session", status_code=204, tags=["licence"])
async def close_session(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/api")
