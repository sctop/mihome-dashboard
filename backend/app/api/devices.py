from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_auth
from app.db.models import DeviceMetric, MiAccount, MiDevice, MiHome, MiRoom
from app.db.notify import CHANNEL_CONFIG_CHANGED, pg_notify
from app.db.session import get_db

router = APIRouter(tags=["devices"], dependencies=[Depends(require_auth)])


class ScopeToggleRequest(BaseModel):
    enabled: bool | None = None
    poll_enabled: bool | None = None
    stats_enabled: bool | None = None
    name: str | None = None


class DeviceUpdateRequest(BaseModel):
    custom_alias: str | None = None
    enabled: bool | None = None
    poll_enabled: bool | None = None
    stats_enabled: bool | None = None
    billing_enabled: bool | None = None
    energy_scale_factor: float | None = Field(default=None, gt=0.0, le=100.0)
    energy_offset_kwh: float | None = Field(default=None, ge=0.0)
    clear_energy_offset: bool = False
    poll_interval_sec: int | None = Field(default=None, ge=2, le=86400)
    category: str | None = None


class MetricUpdateRequest(BaseModel):
    custom_alias: str | None = None
    poll_enabled: bool | None = None
    stats_enabled: bool | None = None
    poll_interval_override: int | None = Field(default=None, ge=2, le=86400)
    clear_interval_override: bool = False
    scale_factor: float | None = Field(default=None, gt=0)
    unit: str | None = None
    semantic_role: str | None = None


class BulkDeviceUpdateRequest(BaseModel):
    device_ids: list[uuid.UUID]
    enabled: bool | None = None
    poll_enabled: bool | None = None
    stats_enabled: bool | None = None
    billing_enabled: bool | None = None
    poll_interval_sec: int | None = Field(default=None, ge=2, le=86400)


class BillingSelectionRequest(BaseModel):
    enabled_device_ids: list[uuid.UUID]
    candidate_device_ids: list[uuid.UUID] | None = None


def _serialize_metric(m: DeviceMetric) -> dict[str, Any]:
    return {
        "id": m.id,
        "device_id": str(m.device_id),
        "siid": m.siid,
        "piid": m.piid,
        "prop_key": m.prop_key,
        "service_name": m.service_name,
        "display_name": m.display_name,
        "custom_alias": m.custom_alias,
        "effective_name": m.effective_name,
        "value_type": m.value_type,
        "semantic_role": m.semantic_role,
        "unit": m.unit or "",
        "scale_factor": m.scale_factor,
        "value_map": m.value_map,
        "poll_enabled": m.poll_enabled,
        "stats_enabled": m.stats_enabled,
        "poll_interval_override": m.poll_interval_override,
        "last_value_num": m.last_value_num,
        "last_value_text": m.last_value_text,
        "last_updated_at": m.last_updated_at.isoformat() if m.last_updated_at else None,
    }


def _serialize_device(
    d: MiDevice,
    home: MiHome | None = None,
    room: MiRoom | None = None,
    include_all_metrics: bool = False,
) -> dict[str, Any]:
    metrics = sorted(d.metrics, key=lambda x: (not x.poll_enabled, x.siid, x.piid))
    shown = metrics if include_all_metrics else [m for m in metrics if m.poll_enabled]
    return {
        "id": str(d.id),
        "account_id": str(d.account_id),
        "home_id": str(d.home_id) if d.home_id else None,
        "home_name": home.name if home else None,
        "room_id": str(d.room_id) if d.room_id else None,
        "room_name": room.name if room else None,
        "did": d.did,
        "region": d.region,
        "model": d.model,
        "spec_type": d.spec_type,
        "name": d.name,
        "custom_alias": d.custom_alias,
        "effective_name": d.effective_name,
        "category": d.category,
        "local_ip": d.local_ip,
        "mac": d.mac,
        "is_online": d.is_online,
        "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
        "enabled": d.enabled,
        "home_enabled": home.enabled if home else True,
        "effective_enabled": bool(d.enabled and (home.enabled if home else True)),
        "poll_enabled": d.poll_enabled,
        "stats_enabled": d.stats_enabled,
        "billing_enabled": d.billing_enabled,
        "energy_scale_factor": d.energy_scale_factor,
        "energy_offset_kwh": d.energy_offset_kwh,
        "energy_offset_as_of": d.energy_offset_as_of.isoformat() if d.energy_offset_as_of else None,
        "poll_interval_sec": d.poll_interval_sec,
        "total_metrics_count": len(metrics),
        "active_metrics_count": sum(1 for m in metrics if m.poll_enabled),
        "metrics": [_serialize_metric(m) for m in shown],
    }


@router.get("/inventory")
async def get_inventory_tree(
    include_disabled: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return active non-calibration-only Accounts -> Homes -> Rooms -> Devices hierarchy.

    By default (`include_disabled=False`), disabled homes and disabled devices (as well as devices
    belonging to disabled homes) are completely excluded. Management views pass
    `include_disabled=True` so disabled homes/devices can be inspected and re-enabled.
    """
    accounts = (
        await db.scalars(
            select(MiAccount)
            .where(MiAccount.enabled.is_(True), MiAccount.calibration_only.is_(False))
            .order_by(MiAccount.created_at.asc())
        )
    ).all()
    active_account_ids = [a.id for a in accounts]
    if not active_account_ids:
        return {"accounts": [], "homes": [], "devices": []}

    homes = (
        await db.scalars(
            select(MiHome)
            .where(MiHome.account_id.in_(active_account_ids))
            .order_by(MiHome.region.asc(), MiHome.name.asc())
        )
    ).all()
    home_ids = [h.id for h in homes]
    rooms = (
        (
            await db.scalars(
                select(MiRoom).where(MiRoom.home_id.in_(home_ids)).order_by(MiRoom.name.asc())
            )
        ).all()
        if home_ids
        else []
    )
    devices = (
        await db.scalars(
            select(MiDevice)
            .where(MiDevice.account_id.in_(active_account_ids))
            .options(selectinload(MiDevice.metrics))
            .order_by(MiDevice.category.asc(), MiDevice.name.asc())
        )
    ).all()

    homes_map = {h.id: h for h in homes}
    rooms_map = {r.id: r for r in rooms}

    visible_homes = homes if include_disabled else [h for h in homes if h.enabled]
    visible_devices = (
        devices
        if include_disabled
        else [
            d
            for d in devices
            if d.enabled and (not d.home_id or (d.home_id in homes_map and homes_map[d.home_id].enabled))
        ]
    )

    rooms_by_home: dict[uuid.UUID, list[MiRoom]] = {}
    for r in rooms:
        rooms_by_home.setdefault(r.home_id, []).append(r)

    devices_by_home: dict[uuid.UUID | None, list[MiDevice]] = {}
    for d in visible_devices:
        devices_by_home.setdefault(d.home_id, []).append(d)

    homes_out = []
    for h in visible_homes:
        h_rooms = rooms_by_home.get(h.id, [])
        h_devs = devices_by_home.get(h.id, [])
        homes_out.append(
            {
                "id": str(h.id),
                "account_id": str(h.account_id),
                "mi_home_id": h.mi_home_id,
                "region": h.region,
                "name": h.name,
                "enabled": h.enabled,
                "poll_enabled": h.poll_enabled,
                "stats_enabled": h.stats_enabled,
                "device_count": len(h_devs),
                "enabled_device_count": sum(1 for d in h_devs if d.enabled and h.enabled),
                "rooms": [
                    {
                        "id": str(r.id),
                        "home_id": str(r.home_id),
                        "mi_room_id": r.mi_room_id,
                        "name": r.name,
                        "poll_enabled": r.poll_enabled,
                        "stats_enabled": r.stats_enabled,
                        "device_count": sum(1 for d in h_devs if d.room_id == r.id),
                    }
                    for r in h_rooms
                ],
            }
        )

    devices_out = [
        _serialize_device(
            d,
            home=homes_map.get(d.home_id) if d.home_id else None,
            room=rooms_map.get(d.room_id) if d.room_id else None,
            include_all_metrics=True,
        )
        for d in visible_devices
    ]

    return {
        "accounts": [
            {
                "id": str(a.id),
                "label": a.label,
                "auth_type": a.auth_type,
                "status": a.status,
                "detected_regions": a.detected_regions,
            }
            for a in accounts
        ],
        "homes": homes_out,
        "devices": devices_out,
    }


@router.get("/devices")
async def list_devices(
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    include_all_metrics: bool = Query(default=False),
    include_disabled: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(MiDevice)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .where(MiAccount.enabled.is_(True), MiAccount.calibration_only.is_(False))
        .options(selectinload(MiDevice.metrics))
    )
    if not include_disabled:
        stmt = stmt.where(
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
        )
    if home_id:
        stmt = stmt.where(MiDevice.home_id == home_id)
    if room_id:
        stmt = stmt.where(MiDevice.room_id == room_id)
    if category and category != "all":
        stmt = stmt.where(MiDevice.category == category)

    devices = (await db.scalars(stmt.order_by(MiDevice.category.asc(), MiDevice.name.asc()))).all()
    homes_map = {h.id: h for h in (await db.scalars(select(MiHome))).all()}
    rooms_map = {r.id: r for r in (await db.scalars(select(MiRoom))).all()}

    if q:
        needle = q.strip().lower()
        devices = [
            d
            for d in devices
            if needle in d.effective_name.lower()
            or needle in d.model.lower()
            or needle in d.did.lower()
            or (d.room_id and d.room_id in rooms_map and needle in rooms_map[d.room_id].name.lower())
        ]

    return {
        "devices": [
            _serialize_device(
                d,
                home=homes_map.get(d.home_id) if d.home_id else None,
                room=rooms_map.get(d.room_id) if d.room_id else None,
                include_all_metrics=include_all_metrics,
            )
            for d in devices
        ]
    }


@router.get("/devices/{device_id}")
async def get_device_detail(
    device_id: uuid.UUID,
    include_disabled: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(MiDevice)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .options(selectinload(MiDevice.metrics))
        .where(
            MiDevice.id == device_id,
            MiAccount.enabled.is_(True),
            MiAccount.calibration_only.is_(False),
        )
    )
    if not include_disabled:
        stmt = stmt.where(
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
        )
    dev = await db.scalar(stmt)
    if not dev:
        raise HTTPException(status_code=404, detail="Device not found")
    home = await db.get(MiHome, dev.home_id) if dev.home_id else None
    room = await db.get(MiRoom, dev.room_id) if dev.room_id else None
    return _serialize_device(dev, home=home, room=room, include_all_metrics=True)


@router.patch("/homes/{home_id}")
async def update_home(
    home_id: uuid.UUID, body: ScopeToggleRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    home = await db.get(MiHome, home_id)
    if not home:
        raise HTTPException(status_code=404, detail="Home not found")
    if body.enabled is not None:
        home.enabled = body.enabled
    if body.poll_enabled is not None:
        home.poll_enabled = body.poll_enabled
    if body.stats_enabled is not None:
        home.stats_enabled = body.stats_enabled
    if body.name is not None:
        home.name = body.name
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "home_updated", "home_id": str(home_id)})
    await db.commit()
    return {"ok": True}


@router.patch("/rooms/{room_id}")
async def update_room(
    room_id: uuid.UUID, body: ScopeToggleRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    room = await db.get(MiRoom, room_id)
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    if body.poll_enabled is not None:
        room.poll_enabled = body.poll_enabled
    if body.stats_enabled is not None:
        room.stats_enabled = body.stats_enabled
    if body.name is not None:
        room.name = body.name
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "room_updated", "room_id": str(room_id)})
    await db.commit()
    return {"ok": True}


@router.patch("/devices/{device_id}")
async def update_device(
    device_id: uuid.UUID, body: DeviceUpdateRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    dev = await db.get(MiDevice, device_id)
    if not dev:
        raise HTTPException(status_code=404, detail="Device not found")
    if body.custom_alias is not None:
        dev.custom_alias = body.custom_alias.strip() or None
    if body.enabled is not None:
        dev.enabled = body.enabled
    if body.poll_enabled is not None:
        dev.poll_enabled = body.poll_enabled
    if body.stats_enabled is not None:
        dev.stats_enabled = body.stats_enabled
    if body.billing_enabled is not None:
        dev.billing_enabled = body.billing_enabled
    if body.energy_scale_factor is not None:
        dev.energy_scale_factor = float(body.energy_scale_factor)
    if body.clear_energy_offset:
        dev.energy_offset_kwh = 0.0
        dev.energy_offset_as_of = None
    elif body.energy_offset_kwh is not None:
        from app.db.models import utcnow

        dev.energy_offset_kwh = float(body.energy_offset_kwh)
        dev.energy_offset_as_of = utcnow() if dev.energy_offset_kwh > 0 else None
    if body.poll_interval_sec is not None:
        dev.poll_interval_sec = body.poll_interval_sec
    if body.category is not None:
        dev.category = body.category
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "device_updated", "device_id": str(device_id)})
    await db.commit()
    return {"ok": True}


@router.post("/devices/bulk-update")
async def bulk_update_devices(
    body: BulkDeviceUpdateRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    if not body.device_ids:
        return {"ok": True, "updated": 0}
    devs = (await db.scalars(select(MiDevice).where(MiDevice.id.in_(body.device_ids)))).all()
    for dev in devs:
        if body.enabled is not None:
            dev.enabled = body.enabled
        if body.poll_enabled is not None:
            dev.poll_enabled = body.poll_enabled
        if body.stats_enabled is not None:
            dev.stats_enabled = body.stats_enabled
        if body.billing_enabled is not None:
            dev.billing_enabled = body.billing_enabled
        if body.poll_interval_sec is not None:
            dev.poll_interval_sec = body.poll_interval_sec
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "devices_bulk_updated"})
    await db.commit()
    return {"ok": True, "updated": len(devs)}


@router.post("/devices/billing-selection")
async def set_billing_devices(
    body: BillingSelectionRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Explicitly set which devices are included in electricity billing calculations."""
    enabled_set = set(body.enabled_device_ids)
    stmt = select(MiDevice)
    if body.candidate_device_ids is not None:
        stmt = stmt.where(MiDevice.id.in_(body.candidate_device_ids))
    devs = (await db.scalars(stmt)).all()
    for dev in devs:
        dev.billing_enabled = dev.id in enabled_set
    await db.commit()
    return {"ok": True, "enabled_count": sum(1 for d in devs if d.billing_enabled)}


@router.patch("/metrics/{metric_id}")
async def update_metric(
    metric_id: int, body: MetricUpdateRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    metric = await db.get(DeviceMetric, metric_id)
    if not metric:
        raise HTTPException(status_code=404, detail="Metric not found")
    if body.custom_alias is not None:
        metric.custom_alias = body.custom_alias.strip() or None
    if body.poll_enabled is not None:
        metric.poll_enabled = body.poll_enabled
    if body.stats_enabled is not None:
        metric.stats_enabled = body.stats_enabled
    if body.clear_interval_override:
        metric.poll_interval_override = None
    elif body.poll_interval_override is not None:
        metric.poll_interval_override = body.poll_interval_override
    if body.scale_factor is not None:
        metric.scale_factor = body.scale_factor
    if body.unit is not None:
        metric.unit = body.unit.strip() or None
    if body.semantic_role is not None:
        metric.semantic_role = body.semantic_role

    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "metric_updated", "metric_id": metric_id})
    await db.commit()
    return {"ok": True, "metric": _serialize_metric(metric)}
