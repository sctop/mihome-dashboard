from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.core.config import get_settings
from app.db.models import MiAccount, MiDevice, MiHome, TariffPlan
from app.db.session import get_db
from app.services.calibration_service import (
    resolve_energy_baseline,
    run_micloud_calibration_provider,
    serialize_baseline,
    upsert_energy_baseline,
)

router = APIRouter(prefix="/tariffs", tags=["tariffs"], dependencies=[Depends(require_auth)])


class TariffPlanPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    home_id: uuid.UUID | None = None
    currency: str = "CNY"
    currency_symbol: str = "¥"
    mode: str = "tou_tiered"  # flat | tou | tiered | tou_tiered
    flat_rate: float = Field(default=0.55, ge=0)
    tou_rules: list[dict[str, Any]] = Field(default_factory=list)
    tier_rules: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class DeviceCalibrationItem(BaseModel):
    device_id: uuid.UUID
    energy_scale_factor: float = Field(default=1.0, gt=0.0, le=100.0)
    energy_offset_kwh: float = Field(default=0.0, ge=0.0)


class CalibrationUpdateRequest(BaseModel):
    home_id: uuid.UUID | None = None
    as_of: datetime | None = None
    today_base_kwh: float = Field(default=0.0, ge=0.0)
    month_base_kwh: float = Field(default=0.0, ge=0.0)
    year_prior_kwh: float = Field(default=0.0, ge=0.0)
    source: str = "manual"
    provider_account_id: uuid.UUID | None = None
    auto_sync_enabled: bool = False
    auto_sync_interval_min: int = Field(default=60, ge=15, le=1440)
    devices: list[DeviceCalibrationItem] = Field(default_factory=list)


class ProviderSyncRequest(BaseModel):
    provider_account_id: uuid.UUID
    home_id: uuid.UUID | None = None
    apply: bool = False
    apply_device_offsets: bool = False
    tz: str | None = None


def _serialize(p: TariffPlan) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "name": p.name,
        "home_id": str(p.home_id) if p.home_id else None,
        "currency": p.currency,
        "currency_symbol": p.currency_symbol,
        "mode": p.mode,
        "flat_rate": p.flat_rate,
        "tou_rules": p.tou_rules or [],
        "tier_rules": p.tier_rules or {},
        "is_default": p.is_default,
    }


# ----------------------------------------------------------------------
# Static calibration routes MUST be declared before /{plan_id}
# ----------------------------------------------------------------------
@router.get("/calibration")
async def get_calibration(
    home_id: uuid.UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    baseline = await resolve_energy_baseline(db, home_id=home_id)
    # Disabled accounts (enabled=False) are strictly excluded everywhere, including calibration.
    # Calibration-only accounts (enabled=True, calibration_only=True) are visible right here!
    providers = (
        await db.scalars(
            select(MiAccount)
            .where(
                MiAccount.auth_type.in_(["micloud", "demo"]),
                MiAccount.enabled.is_(True),
            )
            .order_by(MiAccount.calibration_only.desc(), MiAccount.created_at.asc())
        )
    ).all()

    dev_stmt = (
        select(MiDevice)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .where(
            MiAccount.enabled.is_(True),
            MiAccount.calibration_only.is_(False),
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
            MiDevice.category.in_(["power", "climate"]),
        )
    )
    if home_id:
        dev_stmt = dev_stmt.where(MiDevice.home_id == home_id)
    devs = (await db.scalars(dev_stmt.order_by(MiDevice.name.asc()))).all()

    return {
        "baseline": serialize_baseline(baseline),
        "providers": [
            {
                "id": str(a.id),
                "label": a.label,
                "auth_type": a.auth_type,
                "calibration_only": a.calibration_only,
                "mi_user_id": a.mi_user_id,
                "status": a.status,
                "detected_regions": a.detected_regions or [],
            }
            for a in providers
        ],
        "devices": [
            {
                "device_id": str(d.id),
                "device_name": d.effective_name,
                "did": d.did,
                "model": d.model,
                "billing_enabled": d.billing_enabled,
                "energy_scale_factor": d.energy_scale_factor,
                "energy_offset_kwh": d.energy_offset_kwh,
                "energy_offset_as_of": d.energy_offset_as_of.isoformat() if d.energy_offset_as_of else None,
            }
            for d in devs
        ],
    }


@router.put("/calibration")
async def save_calibration(
    body: CalibrationUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    as_of = body.as_of.astimezone(timezone.utc) if body.as_of else datetime.now(timezone.utc)
    row = await upsert_energy_baseline(
        db=db,
        home_id=body.home_id,
        as_of=as_of,
        today_base_kwh=body.today_base_kwh,
        month_base_kwh=body.month_base_kwh,
        year_prior_kwh=body.year_prior_kwh,
        source=body.source,
        provider_account_id=body.provider_account_id,
        auto_sync_enabled=body.auto_sync_enabled,
        auto_sync_interval_min=body.auto_sync_interval_min,
    )

    for item in body.devices:
        dev = await db.get(MiDevice, item.device_id)
        if dev:
            dev.energy_scale_factor = float(item.energy_scale_factor)
            dev.energy_offset_kwh = float(item.energy_offset_kwh)
            dev.energy_offset_as_of = as_of if dev.energy_offset_kwh > 0 else None

    await db.commit()
    return {"ok": True, "baseline": serialize_baseline(row)}


@router.post("/calibration/sync-provider")
async def sync_calibration_provider(
    body: ProviderSyncRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tz_name = body.tz or get_settings().tz
    try:
        res = await run_micloud_calibration_provider(
            db=db,
            provider_account_id=body.provider_account_id,
            home_id=body.home_id,
            tz_name=tz_name,
            apply=body.apply,
            apply_device_offsets=body.apply_device_offsets,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"从米家云端拉取统计失败: {exc}") from exc
    return {"ok": True, "result": res}


# ----------------------------------------------------------------------
# Tariff Plan CRUD
# ----------------------------------------------------------------------
@router.get("")
async def list_tariffs(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    plans = (await db.scalars(select(TariffPlan).order_by(TariffPlan.is_default.desc(), TariffPlan.created_at.asc()))).all()
    return {"plans": [_serialize(p) for p in plans]}


@router.post("")
async def create_tariff(body: TariffPlanPayload, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    if body.is_default:
        await db.execute(update(TariffPlan).values(is_default=False))
    p = TariffPlan(
        id=uuid.uuid4(),
        name=body.name.strip(),
        home_id=body.home_id,
        currency=body.currency,
        currency_symbol=body.currency_symbol,
        mode=body.mode,
        flat_rate=body.flat_rate,
        tou_rules=body.tou_rules,
        tier_rules=body.tier_rules,
        is_default=body.is_default,
    )
    db.add(p)
    await db.commit()
    return {"ok": True, "plan": _serialize(p)}


@router.put("/{plan_id}")
async def update_tariff(
    plan_id: uuid.UUID, body: TariffPlanPayload, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    p = await db.get(TariffPlan, plan_id)
    if not p:
        raise HTTPException(status_code=404, detail="Tariff plan not found")
    if body.is_default:
        await db.execute(update(TariffPlan).where(TariffPlan.id != plan_id).values(is_default=False))
    p.name = body.name.strip()
    p.home_id = body.home_id
    p.currency = body.currency
    p.currency_symbol = body.currency_symbol
    p.mode = body.mode
    p.flat_rate = body.flat_rate
    p.tou_rules = body.tou_rules
    p.tier_rules = body.tier_rules
    p.is_default = body.is_default
    await db.commit()
    return {"ok": True, "plan": _serialize(p)}


@router.delete("/{plan_id}")
async def delete_tariff(plan_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    p = await db.get(TariffPlan, plan_id)
    if not p:
        raise HTTPException(status_code=404, detail="Tariff plan not found")
    await db.delete(p)
    await db.commit()
    return {"ok": True}
