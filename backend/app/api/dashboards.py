from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.db.models import DashboardView
from app.db.session import get_db
from app.services.dashboard_service import DEFAULT_OVERVIEW_LAYOUT, ensure_default_resources

router = APIRouter(prefix="/dashboards", tags=["dashboards"], dependencies=[Depends(require_auth)])


class DashboardCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    icon: str = "layout-grid"
    kiosk_include: bool = True
    layout_json: list[dict[str, Any]] = Field(default_factory=list)


class DashboardUpdateRequest(BaseModel):
    name: str | None = None
    icon: str | None = None
    sort_order: int | None = None
    is_default: bool | None = None
    kiosk_include: bool | None = None
    layout_json: list[dict[str, Any]] | None = None


def _serialize(v: DashboardView) -> dict[str, Any]:
    return {
        "id": str(v.id),
        "name": v.name,
        "slug": v.slug,
        "icon": v.icon,
        "sort_order": v.sort_order,
        "is_default": v.is_default,
        "kiosk_include": v.kiosk_include,
        "layout_json": v.layout_json or [],
        "updated_at": v.updated_at.isoformat() if v.updated_at else None,
    }


def _make_slug(name: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    suffix = uuid.uuid4().hex[:6]
    return f"{base}-{suffix}" if base else f"view-{suffix}"


@router.get("")
async def list_dashboards(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    await ensure_default_resources(db)
    await db.commit()
    views = (
        await db.scalars(
            select(DashboardView).order_by(DashboardView.sort_order.asc(), DashboardView.created_at.asc())
        )
    ).all()
    return {"dashboards": [_serialize(v) for v in views]}


@router.post("")
async def create_dashboard(body: DashboardCreateRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    max_order = await db.scalar(select(func.coalesce(func.max(DashboardView.sort_order), 0)))
    v = DashboardView(
        id=uuid.uuid4(),
        name=body.name.strip(),
        slug=_make_slug(body.name),
        icon=body.icon,
        sort_order=int(max_order or 0) + 1,
        is_default=False,
        kiosk_include=body.kiosk_include,
        layout_json=body.layout_json,
    )
    db.add(v)
    await db.commit()
    return {"ok": True, "dashboard": _serialize(v)}


@router.put("/{view_id}")
async def update_dashboard(
    view_id: uuid.UUID, body: DashboardUpdateRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    v = await db.get(DashboardView, view_id)
    if not v:
        raise HTTPException(status_code=404, detail="Dashboard view not found")
    if body.is_default:
        await db.execute(update(DashboardView).where(DashboardView.id != view_id).values(is_default=False))
    if body.name is not None:
        v.name = body.name.strip()
    if body.icon is not None:
        v.icon = body.icon
    if body.sort_order is not None:
        v.sort_order = body.sort_order
    if body.is_default is not None:
        v.is_default = body.is_default
    if body.kiosk_include is not None:
        v.kiosk_include = body.kiosk_include
    if body.layout_json is not None:
        v.layout_json = body.layout_json
    await db.commit()
    return {"ok": True, "dashboard": _serialize(v)}


@router.post("/{view_id}/reset-default")
async def reset_dashboard_template(view_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    v = await db.get(DashboardView, view_id)
    if not v:
        raise HTTPException(status_code=404, detail="Dashboard view not found")
    v.layout_json = DEFAULT_OVERVIEW_LAYOUT
    await db.commit()
    return {"ok": True, "dashboard": _serialize(v)}


@router.delete("/{view_id}")
async def delete_dashboard(view_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    total = await db.scalar(select(func.count(DashboardView.id)))
    if (total or 0) <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last remaining dashboard view")
    v = await db.get(DashboardView, view_id)
    if not v:
        raise HTTPException(status_code=404, detail="Dashboard view not found")
    await db.delete(v)
    await db.commit()
    return {"ok": True}
