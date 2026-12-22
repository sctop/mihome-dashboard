from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_auth
from app.db.models import DeviceMetric, MiAccount, MiDevice, MiHome, VirtualGroup, VirtualGroupItem
from app.db.session import get_db

router = APIRouter(prefix="/groups", tags=["groups"], dependencies=[Depends(require_auth)])


class GroupItemInput(BaseModel):
    metric_id: int
    weight: float = 1.0


class VirtualGroupPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = None
    aggregation: str = Field(default="sum")  # sum | avg | max | min
    semantic_role: str = Field(default="power")
    unit: str | None = "W"
    home_id: uuid.UUID | None = None
    stats_enabled: bool = True
    items: list[GroupItemInput] = Field(default_factory=list)


def _compute_live_group_val(group: VirtualGroup, metrics_map: dict[int, DeviceMetric]) -> float | None:
    vals: list[float] = []
    for it in group.items:
        m = metrics_map.get(it.metric_id)
        if m and m.last_value_num is not None:
            vals.append(float(m.last_value_num) * float(it.weight or 1.0))
    if not vals:
        return None
    agg = group.aggregation.lower()
    if agg == "avg":
        return round(sum(vals) / len(vals), 3)
    if agg == "max":
        return round(max(vals), 3)
    if agg == "min":
        return round(min(vals), 3)
    return round(sum(vals), 3)


@router.get("")
async def list_virtual_groups(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    groups = (
        await db.scalars(
            select(VirtualGroup)
            .outerjoin(MiHome, VirtualGroup.home_id == MiHome.id)
            .where(or_(MiHome.id.is_(None), MiHome.enabled.is_(True)))
            .options(selectinload(VirtualGroup.items))
            .order_by(VirtualGroup.created_at.asc())
        )
    ).all()

    all_mids = {it.metric_id for g in groups for it in g.items}
    metrics_map: dict[int, DeviceMetric] = {}
    devices_map: dict[uuid.UUID, MiDevice] = {}
    if all_mids:
        ms = (
            await db.scalars(
                select(DeviceMetric)
                .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
                .join(MiAccount, MiDevice.account_id == MiAccount.id)
                .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
                .where(
                    DeviceMetric.id.in_(all_mids),
                    MiAccount.enabled.is_(True),
                    MiAccount.calibration_only.is_(False),
                    MiDevice.enabled.is_(True),
                    or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
                )
            )
        ).all()
        metrics_map = {m.id: m for m in ms}
        dids = {m.device_id for m in ms}
        ds = (await db.scalars(select(MiDevice).where(MiDevice.id.in_(dids)))).all() if dids else []
        devices_map = {d.id: d for d in ds}

    out = []
    for g in groups:
        out.append(
            {
                "id": str(g.id),
                "name": g.name,
                "description": g.description,
                "aggregation": g.aggregation,
                "semantic_role": g.semantic_role,
                "unit": g.unit or "",
                "home_id": str(g.home_id) if g.home_id else None,
                "stats_enabled": g.stats_enabled,
                "live_value": _compute_live_group_val(g, metrics_map),
                "items": [
                    {
                        "metric_id": it.metric_id,
                        "weight": it.weight,
                        "metric_name": metrics_map[it.metric_id].effective_name,
                        "device_name": devices_map[metrics_map[it.metric_id].device_id].effective_name
                        if metrics_map[it.metric_id].device_id in devices_map
                        else "",
                        "unit": metrics_map[it.metric_id].unit or "",
                    }
                    for it in g.items
                    if it.metric_id in metrics_map
                ],
            }
        )
    return {"groups": out}


@router.post("")
async def create_virtual_group(body: VirtualGroupPayload, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    g = VirtualGroup(
        id=uuid.uuid4(),
        name=body.name.strip(),
        description=body.description,
        aggregation=body.aggregation,
        semantic_role=body.semantic_role,
        unit=body.unit,
        home_id=body.home_id,
        stats_enabled=body.stats_enabled,
    )
    db.add(g)
    await db.flush()
    for it in body.items:
        db.add(VirtualGroupItem(group_id=g.id, metric_id=it.metric_id, weight=it.weight))
    await db.commit()
    return {"ok": True, "id": str(g.id)}


@router.put("/{group_id}")
async def update_virtual_group(
    group_id: uuid.UUID, body: VirtualGroupPayload, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    g = await db.get(VirtualGroup, group_id)
    if not g:
        raise HTTPException(status_code=404, detail="Virtual group not found")
    g.name = body.name.strip()
    g.description = body.description
    g.aggregation = body.aggregation
    g.semantic_role = body.semantic_role
    g.unit = body.unit
    g.home_id = body.home_id
    g.stats_enabled = body.stats_enabled

    await db.execute(delete(VirtualGroupItem).where(VirtualGroupItem.group_id == group_id))
    for it in body.items:
        db.add(VirtualGroupItem(group_id=g.id, metric_id=it.metric_id, weight=it.weight))
    await db.commit()
    return {"ok": True}


@router.delete("/{group_id}")
async def delete_virtual_group(group_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    g = await db.get(VirtualGroup, group_id)
    if not g:
        raise HTTPException(status_code=404, detail="Virtual group not found")
    await db.delete(g)
    await db.commit()
    return {"ok": True}
