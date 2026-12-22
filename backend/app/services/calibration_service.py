from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import decrypt_credentials
from app.db.models import EnergyBaseline, MiAccount, MiDevice, MiHome, utcnow
from app.miot.micloud_api import MiCloudClient

logger = logging.getLogger(__name__)


def parse_xiaomi_stat_value(raw: Any) -> float | None:
    """Parse Xiaomi SDS statistics value which may be '[1.23]', [1.23], '1.23', 1.23, or dict."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, list):
        return parse_xiaomi_stat_value(raw[0]) if raw else None
    if isinstance(raw, dict):
        for k in ("value", "val", "kwh", "powerCost"):
            if k in raw:
                return parse_xiaomi_stat_value(raw[k])
        return None
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        if s.startswith("[") or s.startswith("{"):
            try:
                return parse_xiaomi_stat_value(json.loads(s))
            except Exception:
                pass
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _normalize_cloud_kwh(val: float, key: str, model: str) -> float:
    """Normalize legacy Xiaomi powerCost values that some models report in Wh instead of kWh."""
    if val < 0:
        return 0.0
    # Legacy lumi/chuangmi powerCost sometimes reports Wh (e.g. 1250 Wh = 1.25 kWh) for a single day
    if key.lower() in ("powercost", "power_cost") and val > 200.0:
        return val / 1000.0
    return val


async def resolve_energy_baseline(
    db: AsyncSession,
    home_id: uuid.UUID | None = None,
) -> EnergyBaseline | None:
    if home_id:
        home = await db.get(MiHome, home_id)
        if home and not home.enabled:
            return None
        row = await db.scalar(select(EnergyBaseline).where(EnergyBaseline.home_id == home_id))
        if row:
            return row
    return await db.scalar(select(EnergyBaseline).where(EnergyBaseline.home_id.is_(None)))


def serialize_baseline(b: EnergyBaseline | None) -> dict[str, Any]:
    if not b:
        return {
            "id": None,
            "home_id": None,
            "as_of": utcnow().isoformat(),
            "today_base_kwh": 0.0,
            "month_base_kwh": 0.0,
            "year_prior_kwh": 0.0,
            "source": "manual",
            "provider_account_id": None,
            "auto_sync_enabled": False,
            "auto_sync_interval_min": 60,
            "source_meta": {},
            "updated_at": None,
        }
    return {
        "id": str(b.id),
        "home_id": str(b.home_id) if b.home_id else None,
        "as_of": b.as_of.isoformat(),
        "today_base_kwh": round(float(b.today_base_kwh or 0.0), 4),
        "month_base_kwh": round(float(b.month_base_kwh or 0.0), 4),
        "year_prior_kwh": round(float(b.year_prior_kwh or 0.0), 4),
        "source": b.source,
        "provider_account_id": str(b.provider_account_id) if b.provider_account_id else None,
        "auto_sync_enabled": b.auto_sync_enabled,
        "auto_sync_interval_min": b.auto_sync_interval_min,
        "source_meta": b.source_meta or {},
        "updated_at": b.updated_at.isoformat() if b.updated_at else None,
    }


async def upsert_energy_baseline(
    db: AsyncSession,
    home_id: uuid.UUID | None,
    as_of: datetime,
    today_base_kwh: float,
    month_base_kwh: float,
    year_prior_kwh: float,
    source: str = "manual",
    provider_account_id: uuid.UUID | None = None,
    auto_sync_enabled: bool = False,
    auto_sync_interval_min: int = 60,
    source_meta: dict[str, Any] | None = None,
) -> EnergyBaseline:
    if home_id:
        row = await db.scalar(select(EnergyBaseline).where(EnergyBaseline.home_id == home_id))
    else:
        row = await db.scalar(select(EnergyBaseline).where(EnergyBaseline.home_id.is_(None)))

    if row is None:
        row = EnergyBaseline(
            id=uuid.uuid4(),
            home_id=home_id,
            as_of=as_of,
            today_base_kwh=max(0.0, float(today_base_kwh)),
            month_base_kwh=max(0.0, float(month_base_kwh)),
            year_prior_kwh=max(0.0, float(year_prior_kwh)),
            source=source,
            provider_account_id=provider_account_id,
            auto_sync_enabled=auto_sync_enabled,
            auto_sync_interval_min=max(15, int(auto_sync_interval_min)),
            source_meta=source_meta or {},
        )
        db.add(row)
    else:
        row.as_of = as_of
        row.today_base_kwh = max(0.0, float(today_base_kwh))
        row.month_base_kwh = max(0.0, float(month_base_kwh))
        row.year_prior_kwh = max(0.0, float(year_prior_kwh))
        row.source = source
        row.provider_account_id = provider_account_id
        row.auto_sync_enabled = auto_sync_enabled
        row.auto_sync_interval_min = max(15, int(auto_sync_interval_min))
        if source_meta is not None:
            row.source_meta = source_meta
    await db.flush()
    return row


def _candidate_stat_keys_for_device(device: MiDevice) -> list[str]:
    """Build ordered candidate Xiaomi SDS statistics keys for a device."""
    keys: list[str] = []
    # 1. Exact MIoT spec siid.piid for numeric energy property (e.g. '11.1' for xiaomi.plug.04)
    for m in device.metrics:
        if m.semantic_role == "energy" and m.value_type == "numeric":
            k = f"{m.siid}.{m.piid}"
            if k not in keys:
                keys.append(k)
    # 2. Classic Xiaomi powerCost & common spec slots
    for fallback in ("powerCost", "11.1", "3.1", "5.1"):
        if fallback not in keys:
            keys.append(fallback)
    return keys


async def _fetch_cloud_device_kwh(
    client: MiCloudClient,
    device: MiDevice,
    day_start_ts: int,
    month_start_ts: int,
    year_start_ts: int,
    now_ts: int,
) -> dict[str, Any]:
    """Query Xiaomi Cloud /v2/user/statistics (and fallback) for today/month/year kWh of one DID."""
    keys = _candidate_stat_keys_for_device(device)
    matched_key: str | None = None
    month_daily_rows: list[dict[str, Any]] = []

    for key in keys:
        try:
            rows = await client.get_device_statistics(
                region=device.region,
                did=device.did,
                data_type="stat_day_v3",
                key=key,
                time_start=month_start_ts,
                time_end=now_ts,
                limit=60,
            )
            if rows:
                matched_key = key
                month_daily_rows = rows
                break
        except Exception as exc:
            logger.debug("stat_day_v3 failed for did=%s key=%s: %s", device.did, key, exc)
        await asyncio.sleep(0.15)

    # Legacy fallback: /user/get_user_device_data
    if not matched_key:
        for key in ("powerCost", keys[0]):
            try:
                rows = await client.get_user_device_data(
                    region=device.region,
                    did=device.did,
                    data_type="stat_day_v3",
                    key=key,
                    time_start=month_start_ts,
                    time_end=now_ts,
                    limit=60,
                )
                if rows:
                    matched_key = key
                    month_daily_rows = rows
                    break
            except Exception as exc:
                logger.debug("get_user_device_data failed for did=%s key=%s: %s", device.did, key, exc)
            await asyncio.sleep(0.15)

    if not matched_key:
        return {
            "status": "no_cloud_data",
            "stat_key": None,
            "today_kwh": 0.0,
            "month_kwh": 0.0,
            "year_kwh": 0.0,
        }

    today_kwh = 0.0
    month_kwh = 0.0
    for entry in month_daily_rows:
        t_val = int(entry.get("time") or 0)
        val = parse_xiaomi_stat_value(entry.get("value"))
        if val is None:
            continue
        kwh = _normalize_cloud_kwh(val, matched_key, device.model)
        if t_val >= month_start_ts:
            month_kwh += kwh
        if t_val >= day_start_ts:
            today_kwh += kwh

    # Fetch yearly monthly totals for tiered tariff prior cumulative kWh
    year_kwh = month_kwh
    await asyncio.sleep(0.2)
    try:
        year_rows = await client.get_device_statistics(
            region=device.region,
            did=device.did,
            data_type="stat_month_v3",
            key=matched_key,
            time_start=year_start_ts,
            time_end=now_ts,
            limit=24,
        )
        if year_rows:
            summed = 0.0
            for entry in year_rows:
                val = parse_xiaomi_stat_value(entry.get("value"))
                if val is not None:
                    summed += _normalize_cloud_kwh(val, matched_key, device.model)
            year_kwh = max(month_kwh, summed)
    except Exception as exc:
        logger.debug("stat_month_v3 failed for did=%s: %s", device.did, exc)

    return {
        "status": "ok",
        "stat_key": matched_key,
        "today_kwh": round(today_kwh, 4),
        "month_kwh": round(month_kwh, 4),
        "year_kwh": round(year_kwh, 4),
    }


async def run_micloud_calibration_provider(
    db: AsyncSession,
    provider_account_id: uuid.UUID,
    home_id: uuid.UUID | None = None,
    tz_name: str = "Asia/Shanghai",
    apply: bool = False,
    apply_device_offsets: bool = False,
) -> dict[str, Any]:
    """Provider B: Fetch official Xiaomi Cloud energy stats via Mi Cloud RC4 API to auto-fill Layer A.

    Matches billing-enabled devices across ALL accounts by DID so users polling via official OAuth2
    can use a Mi Cloud QR/password account purely as a low-frequency calibration provider.
    """
    provider_acc = await db.get(MiAccount, provider_account_id)
    if not provider_acc:
        raise ValueError("Calibration provider account not found")
    if not provider_acc.enabled:
        raise ValueError("该校准源账号已被禁用，请先在「系统与账号设置」中启用或设为「仅用于电费校准」")
    if provider_acc.auth_type not in ("micloud", "demo"):
        raise ValueError(
            "小米官方 OAuth2 网关未开放历史用电统计接口，请选择已绑定的「传统 Mi Cloud（扫码/密码）」账号作为自动校准源"
        )

    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")

    now_utc = datetime.now(timezone.utc)
    local_now = now_utc.astimezone(tz)
    today_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    year_start = local_now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    # Find all billing-enabled devices belonging to active accounts, enabled homes, and enabled devices
    stmt = (
        select(MiDevice)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .options(selectinload(MiDevice.metrics))
        .where(
            MiAccount.enabled.is_(True),
            MiAccount.calibration_only.is_(False),
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
            MiDevice.billing_enabled.is_(True),
            MiDevice.stats_enabled.is_(True),
        )
    )
    if home_id:
        stmt = stmt.where(MiDevice.home_id == home_id)
    all_billed_devs = (await db.scalars(stmt)).all()

    # Deduplicate by DID (prefer OAuth2 / active polling device if both OAuth2 & MiCloud synced same DID)
    power_devs_by_did: dict[str, MiDevice] = {}
    for d in all_billed_devs:
        has_pe = any(
            m.value_type == "numeric" and m.semantic_role in ("power", "energy")
            for m in d.metrics
        )
        if not has_pe:
            continue
        prev = power_devs_by_did.get(d.did)
        if prev is None or (d.poll_enabled and not prev.poll_enabled):
            power_devs_by_did[d.did] = d

    target_devices = list(power_devs_by_did.values())

    # Local 5s today integral for side-by-side comparison
    from app.services.query_service import _device_hourly_kwh

    local_hourly, _ = await _device_hourly_kwh(
        db, today_start, now_utc, home_id=home_id, apply_calibration=False
    )

    per_device_results: list[dict[str, Any]] = []
    total_today = 0.0
    total_month = 0.0
    total_year = 0.0

    if provider_acc.auth_type == "demo":
        for d in target_devices:
            local_t = sum(v for _, v in local_hourly.get(d.id, []))
            cloud_t = round(max(local_t * 1.03, 1.25), 4)
            cloud_m = round(cloud_t * max(1, local_now.day), 4)
            cloud_y = round(cloud_m * max(1, local_now.month), 4)
            suggested_scale = round(cloud_t / local_t, 4) if local_t > 0.05 else 1.0
            total_today += cloud_t
            total_month += cloud_m
            total_year += cloud_y
            per_device_results.append(
                {
                    "device_id": str(d.id),
                    "device_name": d.effective_name,
                    "did": d.did,
                    "model": d.model,
                    "status": "ok",
                    "stat_key": "demo_cloud",
                    "today_kwh": cloud_t,
                    "month_kwh": cloud_m,
                    "year_kwh": cloud_y,
                    "local_today_kwh": round(local_t, 4),
                    "suggested_scale": suggested_scale,
                }
            )
    else:
        creds = decrypt_credentials(provider_acc.encrypted_credentials)
        client = MiCloudClient(creds)
        try:
            for d in target_devices:
                local_t = sum(v for _, v in local_hourly.get(d.id, []))
                try:
                    st = await _fetch_cloud_device_kwh(
                        client=client,
                        device=d,
                        day_start_ts=int(today_start.timestamp()),
                        month_start_ts=int(month_start.timestamp()),
                        year_start_ts=int(year_start.timestamp()),
                        now_ts=int(now_utc.timestamp()),
                    )
                    # If cloud has no record (e.g. legacy acpartner without cloud stats), retain local today kWh
                    eff_today = st["today_kwh"] if st["status"] == "ok" else round(local_t, 4)
                    eff_month = st["month_kwh"] if st["status"] == "ok" else round(local_t, 4)
                    eff_year = st["year_kwh"] if st["status"] == "ok" else round(local_t, 4)
                    total_today += eff_today
                    total_month += eff_month
                    total_year += eff_year
                    suggested_scale = (
                        round(eff_today / local_t, 4)
                        if st["status"] == "ok" and local_t > 0.05 and eff_today > 0.05
                        else 1.0
                    )
                    per_device_results.append(
                        {
                            "device_id": str(d.id),
                            "device_name": d.effective_name,
                            "did": d.did,
                            "model": d.model,
                            "status": st["status"],
                            "stat_key": st["stat_key"],
                            "today_kwh": eff_today,
                            "month_kwh": eff_month,
                            "year_kwh": eff_year,
                            "local_today_kwh": round(local_t, 4),
                            "suggested_scale": suggested_scale,
                        }
                    )
                except Exception as exc:
                    logger.warning("Cloud stats query failed for did=%s: %s", d.did, exc)
                    per_device_results.append(
                        {
                            "device_id": str(d.id),
                            "device_name": d.effective_name,
                            "did": d.did,
                            "model": d.model,
                            "status": "error",
                            "error": str(exc),
                            "stat_key": None,
                            "today_kwh": round(local_t, 4),
                            "month_kwh": round(local_t, 4),
                            "year_kwh": round(local_t, 4),
                            "local_today_kwh": round(local_t, 4),
                            "suggested_scale": 1.0,
                        }
                    )
                await asyncio.sleep(0.35)
        finally:
            await client.close()

    summary = {
        "as_of": now_utc.isoformat(),
        "provider_account_id": str(provider_acc.id),
        "provider_label": provider_acc.label,
        "today_base_kwh": round(total_today, 4),
        "month_base_kwh": round(total_month, 4),
        "year_prior_kwh": round(total_year, 4),
        "matched_devices": sum(1 for x in per_device_results if x["status"] == "ok"),
        "total_devices": len(per_device_results),
        "per_device": per_device_results,
    }

    if apply:
        existing = await resolve_energy_baseline(db, home_id=home_id)
        await upsert_energy_baseline(
            db=db,
            home_id=home_id,
            as_of=now_utc,
            today_base_kwh=summary["today_base_kwh"],
            month_base_kwh=summary["month_base_kwh"],
            year_prior_kwh=summary["year_prior_kwh"],
            source="micloud_stats",
            provider_account_id=provider_acc.id,
            auto_sync_enabled=existing.auto_sync_enabled if existing else False,
            auto_sync_interval_min=existing.auto_sync_interval_min if existing else 60,
            source_meta={
                "provider_label": provider_acc.label,
                "matched_devices": summary["matched_devices"],
                "total_devices": summary["total_devices"],
                "last_synced_at": now_utc.isoformat(),
                "per_device": per_device_results,
            },
        )
        if apply_device_offsets:
            dev_map = {str(d.id): d for d in target_devices}
            for item in per_device_results:
                dev = dev_map.get(item["device_id"])
                if dev and item["status"] == "ok":
                    dev.energy_offset_kwh = float(item["today_kwh"])
                    dev.energy_offset_as_of = now_utc
        await db.commit()

    return summary
