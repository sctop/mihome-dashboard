from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.db.models import (
    AppSetting,
    DashboardView,
    DeviceMetric,
    EnergyHourlyRollup,
    MiDevice,
    MiHome,
    MiRoom,
    VirtualGroup,
)
from app.db.notify import CHANNEL_CONFIG_CHANGED, pg_notify
from app.db.session import get_db
from app.services.rollup_service import (
    COLLECTOR_CONFIG_KEY,
    get_collector_config,
    refresh_energy_rollups,
)

router = APIRouter(prefix="/system", tags=["system"], dependencies=[Depends(require_auth)])

UI_PREFERENCES_KEY = "ui_preferences"
MAX_PREFERENCES_BYTES = 131072  # 128 KB safety cap
MAX_CHART_LEGEND_CHARTS = 200
MAX_CHART_LEGEND_ITEMS = 200


class PreferencesPatchRequest(BaseModel):
    preferences: dict[str, Any] = Field(default_factory=dict)


def _normalize_hidden_series(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        k = item.strip()
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(k)
        if len(out) >= MAX_CHART_LEGEND_ITEMS:
            break
    return out


def merge_ui_preferences(
    current: dict[str, Any] | None,
    patch: dict[str, Any],
) -> dict[str, Any]:
    """Merge UI preferences at section -> field depth.

    Top-level keys (e.g. 'energy', 'analytics', 'timeline', 'chart_legends') merge their
    field keys without overwriting sibling fields, while each field value itself is replaced
    atomically so dict fields (like heatmap_devices_by_role) can cleanly delete keys.
    For 'chart_legends', setting a chart key to None or [] removes that chart entry cleanly.
    """
    merged: dict[str, Any] = dict(current) if isinstance(current, dict) else {}
    for section, val in patch.items():
        if not isinstance(section, str) or not section:
            continue
        if section == "chart_legends" and isinstance(val, dict):
            existing = merged.get("chart_legends")
            next_charts: dict[str, list[str]] = {}
            if isinstance(existing, dict):
                for ck, cv in existing.items():
                    if isinstance(ck, str) and ck:
                        norm = _normalize_hidden_series(cv)
                        if norm:
                            next_charts[ck] = norm
            for chart_k, hidden_v in val.items():
                if not isinstance(chart_k, str) or not chart_k:
                    continue
                if hidden_v is None:
                    next_charts.pop(chart_k, None)
                    continue
                norm = _normalize_hidden_series(hidden_v)
                if not norm:
                    next_charts.pop(chart_k, None)
                else:
                    next_charts[chart_k] = norm
            if len(next_charts) > MAX_CHART_LEGEND_CHARTS:
                keep_keys = list(next_charts.keys())[-MAX_CHART_LEGEND_CHARTS:]
                next_charts = {k: next_charts[k] for k in keep_keys}
            merged["chart_legends"] = next_charts
        elif isinstance(val, dict) and isinstance(merged.get(section), dict):
            next_sec = dict(merged[section])
            for field_k, field_v in val.items():
                next_sec[field_k] = field_v
            merged[section] = next_sec
        else:
            merged[section] = val
    return merged


def _parse_uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError, AttributeError):
        return None


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw)
    except (ValueError, TypeError):
        return None


def filter_chart_legends(
    chart_legends: dict[str, Any],
    *,
    widgets_by_view: dict[str, set[str]],
    existing_device_ids: set[str],
    existing_metric_ids: set[int],
    existing_group_ids: set[str],
    existing_room_ids: set[str],
    existing_home_ids: set[str],
) -> dict[str, list[str]]:
    """Drop stale chart keys and item references whose underlying entities no longer exist."""
    cleaned: dict[str, list[str]] = {}
    for chart_key, raw_items in chart_legends.items():
        if not isinstance(chart_key, str) or not chart_key:
            continue

        # Validate chart-level references
        if chart_key.startswith("dashboard:"):
            parts = chart_key.split(":", 2)
            if len(parts) != 3:
                continue
            view_uuid = _parse_uuid(parts[1])
            widget_i = parts[2]
            if not view_uuid or str(view_uuid) not in widgets_by_view:
                continue
            if widget_i not in widgets_by_view[str(view_uuid)]:
                continue
        elif chart_key.startswith("device:"):
            parts = chart_key.split(":", 2)
            if len(parts) < 2:
                continue
            dev_uuid = _parse_uuid(parts[1])
            if not dev_uuid or str(dev_uuid) not in existing_device_ids:
                continue

        # Validate series/item-level references
        valid_items: list[str] = []
        for item_key in _normalize_hidden_series(raw_items):
            base_key = item_key[:-5] if item_key.endswith(":prev") else item_key
            if base_key.startswith("metric:"):
                mid = _parse_int(base_key[7:])
                if mid is None or mid not in existing_metric_ids:
                    continue
            elif base_key.startswith("group:"):
                gid = _parse_uuid(base_key[6:])
                if not gid or str(gid) not in existing_group_ids:
                    continue
            elif base_key.startswith("device:"):
                did = _parse_uuid(base_key[7:])
                if not did or str(did) not in existing_device_ids:
                    continue
            elif base_key.startswith("room:"):
                rid = _parse_uuid(base_key[5:])
                if not rid or str(rid) not in existing_room_ids:
                    continue
            elif base_key.startswith("home:"):
                hid = _parse_uuid(base_key[5:])
                if not hid or str(hid) not in existing_home_ids:
                    continue
            valid_items.append(item_key)

        if valid_items:
            cleaned[chart_key] = valid_items

    return cleaned


async def prune_stale_chart_legends(
    db: AsyncSession,
    prefs: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Inspect referenced IDs in chart_legends against the database and remove dead entries."""
    raw_charts = prefs.get("chart_legends")
    if not isinstance(raw_charts, dict) or not raw_charts:
        return prefs, False

    ref_view_ids: set[uuid.UUID] = set()
    ref_device_ids: set[uuid.UUID] = set()
    ref_metric_ids: set[int] = set()
    ref_group_ids: set[uuid.UUID] = set()
    ref_room_ids: set[uuid.UUID] = set()
    ref_home_ids: set[uuid.UUID] = set()

    for chart_key, raw_items in raw_charts.items():
        if not isinstance(chart_key, str):
            continue
        if chart_key.startswith("dashboard:"):
            parts = chart_key.split(":", 2)
            if len(parts) == 3:
                vid = _parse_uuid(parts[1])
                if vid:
                    ref_view_ids.add(vid)
        elif chart_key.startswith("device:"):
            parts = chart_key.split(":", 2)
            if len(parts) >= 2:
                did = _parse_uuid(parts[1])
                if did:
                    ref_device_ids.add(did)

        for item_key in _normalize_hidden_series(raw_items):
            base_key = item_key[:-5] if item_key.endswith(":prev") else item_key
            if base_key.startswith("metric:"):
                mid = _parse_int(base_key[7:])
                if mid is not None:
                    ref_metric_ids.add(mid)
            elif base_key.startswith("group:"):
                gid = _parse_uuid(base_key[6:])
                if gid:
                    ref_group_ids.add(gid)
            elif base_key.startswith("device:"):
                did = _parse_uuid(base_key[7:])
                if did:
                    ref_device_ids.add(did)
            elif base_key.startswith("room:"):
                rid = _parse_uuid(base_key[5:])
                if rid:
                    ref_room_ids.add(rid)
            elif base_key.startswith("home:"):
                hid = _parse_uuid(base_key[5:])
                if hid:
                    ref_home_ids.add(hid)

    widgets_by_view: dict[str, set[str]] = {}
    if ref_view_ids:
        rows = (
            await db.execute(
                select(DashboardView.id, DashboardView.layout_json).where(
                    DashboardView.id.in_(list(ref_view_ids))
                )
            )
        ).all()
        for vid, layout_json in rows:
            w_ids: set[str] = set()
            if isinstance(layout_json, list):
                for item in layout_json:
                    if isinstance(item, dict) and isinstance(item.get("i"), str):
                        w_ids.add(item["i"])
            widgets_by_view[str(vid)] = w_ids

    existing_device_ids: set[str] = set()
    if ref_device_ids:
        rows = (await db.scalars(select(MiDevice.id).where(MiDevice.id.in_(list(ref_device_ids))))).all()
        existing_device_ids = {str(x) for x in rows}

    existing_metric_ids: set[int] = set()
    if ref_metric_ids:
        rows = (
            await db.scalars(select(DeviceMetric.id).where(DeviceMetric.id.in_(list(ref_metric_ids))))
        ).all()
        existing_metric_ids = {int(x) for x in rows}

    existing_group_ids: set[str] = set()
    if ref_group_ids:
        rows = (
            await db.scalars(select(VirtualGroup.id).where(VirtualGroup.id.in_(list(ref_group_ids))))
        ).all()
        existing_group_ids = {str(x) for x in rows}

    existing_room_ids: set[str] = set()
    if ref_room_ids:
        rows = (await db.scalars(select(MiRoom.id).where(MiRoom.id.in_(list(ref_room_ids))))).all()
        existing_room_ids = {str(x) for x in rows}

    existing_home_ids: set[str] = set()
    if ref_home_ids:
        rows = (await db.scalars(select(MiHome.id).where(MiHome.id.in_(list(ref_home_ids))))).all()
        existing_home_ids = {str(x) for x in rows}

    cleaned = filter_chart_legends(
        raw_charts,
        widgets_by_view=widgets_by_view,
        existing_device_ids=existing_device_ids,
        existing_metric_ids=existing_metric_ids,
        existing_group_ids=existing_group_ids,
        existing_room_ids=existing_room_ids,
        existing_home_ids=existing_home_ids,
    )
    if cleaned == raw_charts:
        return prefs, False

    next_prefs = dict(prefs)
    next_prefs["chart_legends"] = cleaned
    return next_prefs, True


class RetentionPolicyRequest(BaseModel):
    raw_retention_days: int | None = Field(
        default=180,
        description="Number of days to keep raw 5s samples; null or 0 keeps raw data forever.",
    )
    compress_after_days: int = Field(default=7, ge=1, le=365)


class CollectorConfigRequest(BaseModel):
    global_poll_interval_sec: int = Field(default=5, ge=2, le=86400)
    energy_max_gap_sec: int = Field(
        default=0,
        ge=0,
        le=86400,
        description="Max gap (seconds) for trapezoidal power integration; 0 disables gap dropping.",
    )
    apply_to_all_devices: bool = True
    reset_metric_overrides: bool = True
    rebuild_energy_rollups: bool = False


async def _get_rollup_stats(db: AsyncSession) -> dict[str, Any]:
    row = (
        await db.execute(
            select(
                func.count(EnergyHourlyRollup.bucket_hour),
                func.min(EnergyHourlyRollup.bucket_hour),
                func.max(EnergyHourlyRollup.bucket_hour),
            )
        )
    ).first()
    return {
        "row_count": int(row[0] or 0) if row else 0,
        "oldest_hour": row[1].isoformat() if row and row[1] else None,
        "newest_hour": row[2].isoformat() if row and row[2] else None,
    }


@router.get("/status")
async def get_system_status(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    hb_row = await db.get(AppSetting, "collector_heartbeat")
    retention_row = await db.get(AppSetting, "retention_policy")
    collector_cfg = await get_collector_config(db)
    rollup_stats = await _get_rollup_stats(db)
    overridden_devices = int(
        (
            await db.scalar(
                select(func.count(MiDevice.id)).where(
                    MiDevice.poll_interval_sec != collector_cfg["global_poll_interval_sec"]
                )
            )
        )
        or 0
    )
    overridden_metrics = int(
        (
            await db.scalar(
                select(func.count(DeviceMetric.id)).where(
                    DeviceMetric.poll_interval_override.is_not(None)
                )
            )
        )
        or 0
    )

    db_stats: dict[str, Any] = {
        "hypertable_size_bytes": 0,
        "hypertable_size_pretty": "0 bytes",
        "chunk_count": 0,
        "compressed_chunks": 0,
        "approx_sample_rows": 0,
    }
    try:
        size_row = (
            await db.execute(
                text(
                    """
                    SELECT
                        hypertable_size('metric_samples') AS total_bytes,
                        pg_size_pretty(hypertable_size('metric_samples')) AS pretty_size
                    """
                )
            )
        ).first()
        if size_row:
            db_stats["hypertable_size_bytes"] = int(size_row[0] or 0)
            db_stats["hypertable_size_pretty"] = str(size_row[1] or "0 bytes")

        chunk_row = (
            await db.execute(
                text(
                    """
                    SELECT
                        count(*) AS total_chunks,
                        count(*) FILTER (WHERE is_compressed) AS compressed_chunks
                    FROM timescaledb_information.chunks
                    WHERE hypertable_name = 'metric_samples'
                    """
                )
            )
        ).first()
        if chunk_row:
            db_stats["chunk_count"] = int(chunk_row[0] or 0)
            db_stats["compressed_chunks"] = int(chunk_row[1] or 0)

        approx_rows = await db.scalar(
            text("SELECT approximate_row_count('metric_samples')")
        )
        db_stats["approx_sample_rows"] = int(approx_rows or 0)
    except Exception:
        pass

    return {
        "collector": hb_row.value_json if hb_row else {"status": "starting"},
        "collector_config": {
            **collector_cfg,
            "overridden_devices": overridden_devices,
            "overridden_metrics": overridden_metrics,
        },
        "energy_rollups": rollup_stats,
        "retention": retention_row.value_json
        if retention_row
        else {"raw_retention_days": 180, "compress_after_days": 7},
        "storage": db_stats,
    }


@router.get("/collector-config")
async def read_collector_config(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    cfg = await get_collector_config(db)
    overridden_devices = int(
        (
            await db.scalar(
                select(func.count(MiDevice.id)).where(
                    MiDevice.poll_interval_sec != cfg["global_poll_interval_sec"]
                )
            )
        )
        or 0
    )
    overridden_metrics = int(
        (
            await db.scalar(
                select(func.count(DeviceMetric.id)).where(
                    DeviceMetric.poll_interval_override.is_not(None)
                )
            )
        )
        or 0
    )
    return {
        "collector_config": {
            **cfg,
            "overridden_devices": overridden_devices,
            "overridden_metrics": overridden_metrics,
        },
        "energy_rollups": await _get_rollup_stats(db),
    }


@router.put("/collector-config")
async def update_collector_config(
    body: CollectorConfigRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    prev_cfg = await get_collector_config(db)
    payload = {
        "global_poll_interval_sec": int(body.global_poll_interval_sec),
        "energy_max_gap_sec": int(body.energy_max_gap_sec),
    }
    row = await db.get(AppSetting, COLLECTOR_CONFIG_KEY)
    if row:
        row.value_json = payload
    else:
        db.add(AppSetting(key=COLLECTOR_CONFIG_KEY, value_json=payload))

    updated_devices = 0
    reset_metrics = 0
    if body.apply_to_all_devices:
        res_d = await db.execute(
            update(MiDevice).values(poll_interval_sec=payload["global_poll_interval_sec"])
        )
        updated_devices = int(res_d.rowcount or 0)
    if body.reset_metric_overrides:
        res_m = await db.execute(
            update(DeviceMetric)
            .where(DeviceMetric.poll_interval_override.is_not(None))
            .values(poll_interval_override=None)
        )
        reset_metrics = int(res_m.rowcount or 0)

    await pg_notify(
        db,
        CHANNEL_CONFIG_CHANGED,
        {
            "event": "collector_config_updated",
            "global_poll_interval_sec": payload["global_poll_interval_sec"],
            "energy_max_gap_sec": payload["energy_max_gap_sec"],
        },
    )
    await db.commit()

    rollup_summary: dict[str, Any] | None = None
    gap_changed = prev_cfg["energy_max_gap_sec"] != payload["energy_max_gap_sec"]
    if body.rebuild_energy_rollups or gap_changed:
        rollup_summary = await refresh_energy_rollups(
            db,
            max_gap_sec=payload["energy_max_gap_sec"],
            full_rebuild=True,
        )

    return {
        "ok": True,
        "collector_config": payload,
        "updated_devices": updated_devices,
        "reset_metrics": reset_metrics,
        "rollup_rebuild": rollup_summary,
        "energy_rollups": await _get_rollup_stats(db),
    }


@router.post("/rebuild-energy-rollups")
async def trigger_rebuild_energy_rollups(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    summary = await refresh_energy_rollups(db, full_rebuild=True)
    return {
        "ok": True,
        "summary": summary,
        "energy_rollups": await _get_rollup_stats(db),
    }


@router.put("/retention")
async def update_retention_policy(
    body: RetentionPolicyRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if body.raw_retention_days is not None and body.raw_retention_days < 0:
        raise HTTPException(status_code=400, detail="raw_retention_days must be >= 0 or null")

    days = None if (body.raw_retention_days is None or body.raw_retention_days == 0) else int(body.raw_retention_days)
    compress_days = int(body.compress_after_days)

    try:
        # Remove existing policies safely before re-applying updated intervals
        await db.execute(text("SELECT remove_retention_policy('metric_samples', if_exists => TRUE);"))
        if days is not None:
            await db.execute(
                text(f"SELECT add_retention_policy('metric_samples', INTERVAL '{days} days', if_not_exists => TRUE);")
            )

        await db.execute(text("SELECT remove_compression_policy('metric_samples', if_exists => TRUE);"))
        await db.execute(
            text(
                f"SELECT add_compression_policy('metric_samples', INTERVAL '{compress_days} days', if_not_exists => TRUE);"
            )
        )
    except Exception as exc:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed updating TimescaleDB policies: {exc}") from exc

    payload = {"raw_retention_days": days, "compress_after_days": compress_days}
    row = await db.get(AppSetting, "retention_policy")
    if row:
        row.value_json = payload
    else:
        db.add(AppSetting(key="retention_policy", value_json=payload))
    await db.commit()
    return {"ok": True, "retention": payload}


@router.get("/preferences")
async def get_ui_preferences(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    row = await db.get(AppSetting, UI_PREFERENCES_KEY)
    prefs = row.value_json if (row and isinstance(row.value_json, dict)) else {}
    if row and prefs.get("chart_legends"):
        try:
            cleaned, changed = await prune_stale_chart_legends(db, prefs)
            if changed:
                row.value_json = cleaned
                await db.commit()
                await db.refresh(row)
                prefs = row.value_json
        except Exception:
            await db.rollback()
    return {
        "preferences": prefs,
        "updated_at": row.updated_at.isoformat() if row else None,
    }


@router.patch("/preferences")
async def patch_ui_preferences(
    body: PreferencesPatchRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await db.get(AppSetting, UI_PREFERENCES_KEY)
    merged = merge_ui_preferences(row.value_json if row else {}, body.preferences)
    encoded = json.dumps(merged, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_PREFERENCES_BYTES:
        raise HTTPException(status_code=400, detail="Preferences payload exceeds maximum allowed size")

    if row:
        row.value_json = merged
    else:
        row = AppSetting(key=UI_PREFERENCES_KEY, value_json=merged)
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return {
        "ok": True,
        "preferences": row.value_json,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
