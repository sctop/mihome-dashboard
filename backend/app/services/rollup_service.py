from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import (
    AppSetting,
    DeviceMetric,
    EnergyHourlyRollup,
    MetricSample,
    MiAccount,
    MiDevice,
    utcnow,
)

logger = logging.getLogger(__name__)

COLLECTOR_CONFIG_KEY = "collector_config"


def floor_utc_hour(dt: datetime) -> datetime:
    u = dt.astimezone(timezone.utc)
    return u.replace(minute=0, second=0, microsecond=0)


def ceil_utc_hour(dt: datetime) -> datetime:
    floored = floor_utc_hour(dt)
    if dt.astimezone(timezone.utc) > floored:
        return floored + timedelta(hours=1)
    return floored


async def get_collector_config(db: AsyncSession) -> dict[str, int]:
    """Read global polling & energy integration config from app_settings."""
    settings = get_settings()
    row = await db.get(AppSetting, COLLECTOR_CONFIG_KEY)
    raw = row.value_json if row and isinstance(row.value_json, dict) else {}
    poll_sec = int(raw.get("global_poll_interval_sec") or settings.default_poll_interval_sec or 5)
    poll_sec = max(2, min(86400, poll_sec))
    # Default energy_max_gap_sec is 0 (no gap cap / integrate across true sample delta)
    max_gap_sec = int(raw.get("energy_max_gap_sec", 0))
    max_gap_sec = max(0, min(86400, max_gap_sec))
    return {
        "global_poll_interval_sec": poll_sec,
        "energy_max_gap_sec": max_gap_sec,
    }


async def compute_raw_hourly_energy(
    db: AsyncSession,
    energy_metric_by_dev: dict[uuid.UUID, DeviceMetric],
    power_metric_by_dev: dict[uuid.UUID, DeviceMetric],
    start: datetime,
    end: datetime,
    max_gap_sec: int = 0,
    clip_to_start: bool = False,
) -> tuple[
    dict[uuid.UUID, dict[datetime, tuple[float, int]]],
    dict[uuid.UUID, dict[datetime, tuple[float, int, float]]],
]:
    """Compute exact hourly energy meter positive-step deltas & trapezoidal power integrals from raw samples.

    Uses a fast single-row lookback prior to `start` per metric so intervals crossing hour
    boundaries are seamlessly captured without gaps or double-counting.
    """
    if start >= end:
        return {}, {}

    lookback_hours = max(24, int(max_gap_sec // 3600) + 2) if max_gap_sec > 0 else 24
    lookback_floor = start - timedelta(hours=lookback_hours)

    meter_out: dict[uuid.UUID, dict[datetime, tuple[float, int]]] = defaultdict(dict)
    power_out: dict[uuid.UUID, dict[datetime, tuple[float, int, float]]] = defaultdict(dict)

    if energy_metric_by_dev:
        e_mids = [m.id for m in energy_metric_by_dev.values()]
        mid_to_dev = {m.id: did for did, m in energy_metric_by_dev.items()}
        sql_e = text(
            """
            WITH lookback AS (
                SELECT DISTINCT ON (metric_id)
                    metric_id, ts, value_num
                FROM metric_samples
                WHERE metric_id = ANY(:mids)
                  AND ts < :start
                  AND ts >= :lookback_floor
                  AND value_num IS NOT NULL
                ORDER BY metric_id, ts DESC
            ),
            window_samples AS (
                SELECT metric_id, ts, value_num
                FROM metric_samples
                WHERE metric_id = ANY(:mids)
                  AND ts >= :start
                  AND ts < :end
                  AND value_num IS NOT NULL
            ),
            combined AS (
                SELECT * FROM lookback
                UNION ALL
                SELECT * FROM window_samples
            ),
            ordered AS (
                SELECT
                    metric_id,
                    ts,
                    value_num AS v,
                    LAG(value_num) OVER (PARTITION BY metric_id ORDER BY ts) AS prev_v
                FROM combined
            )
            SELECT
                metric_id,
                time_bucket(INTERVAL '1 hour', ts) AS bucket,
                SUM(
                    CASE
                        WHEN prev_v IS NULL THEN 0.0
                        WHEN v >= prev_v THEN (v - prev_v)
                        WHEN v >= 0.0 AND v <= 1.0 THEN v
                        ELSE 0.0
                    END
                ) AS kwh,
                COUNT(*) AS sample_count
            FROM ordered
            WHERE ts >= :start AND ts < :end
            GROUP BY metric_id, bucket
            ORDER BY bucket ASC
            """
        )
        rows = (
            await db.execute(
                sql_e,
                {
                    "mids": e_mids,
                    "start": start,
                    "end": end,
                    "lookback_floor": lookback_floor,
                },
            )
        ).all()
        for mid, bucket, kwh, cnt in rows:
            dev_id = mid_to_dev[int(mid)]
            meter_out[dev_id][bucket] = (max(0.0, float(kwh or 0.0)), int(cnt or 0))

    if power_metric_by_dev:
        p_mids = [m.id for m in power_metric_by_dev.values()]
        mid_to_dev = {m.id: did for did, m in power_metric_by_dev.items()}
        dt_expr = (
            "GREATEST(EXTRACT(EPOCH FROM (ts - GREATEST(prev_ts, :start))), 0.0)"
            if clip_to_start
            else "GREATEST(EXTRACT(EPOCH FROM (ts - prev_ts)), 0.0)"
        )
        sql_p = text(
            f"""
            WITH lookback AS (
                SELECT DISTINCT ON (metric_id)
                    metric_id, ts, value_num
                FROM metric_samples
                WHERE metric_id = ANY(:mids)
                  AND ts < :start
                  AND ts >= :lookback_floor
                  AND value_num IS NOT NULL
                ORDER BY metric_id, ts DESC
            ),
            window_samples AS (
                SELECT metric_id, ts, value_num
                FROM metric_samples
                WHERE metric_id = ANY(:mids)
                  AND ts >= :start
                  AND ts < :end
                  AND value_num IS NOT NULL
            ),
            combined AS (
                SELECT * FROM lookback
                UNION ALL
                SELECT * FROM window_samples
            ),
            ordered AS (
                SELECT
                    metric_id,
                    ts,
                    value_num AS w,
                    LAG(ts) OVER (PARTITION BY metric_id ORDER BY ts) AS prev_ts,
                    LAG(value_num) OVER (PARTITION BY metric_id ORDER BY ts) AS prev_w
                FROM combined
            ),
            steps AS (
                SELECT
                    metric_id,
                    ts,
                    w,
                    prev_w,
                    prev_ts,
                    {dt_expr} AS raw_dt,
                    GREATEST(EXTRACT(EPOCH FROM (ts - prev_ts)), 0.0) AS full_dt
                FROM ordered
                WHERE ts >= :start AND ts < :end
            )
            SELECT
                metric_id,
                time_bucket(INTERVAL '1 hour', ts) AS bucket,
                SUM(
                    CASE
                        WHEN prev_ts IS NULL THEN 0.0
                        WHEN :max_gap_sec > 0 AND full_dt > :max_gap_sec THEN 0.0
                        ELSE GREATEST(0.0, (COALESCE(prev_w, w) + w) / 2.0) * raw_dt / 3600000.0
                    END
                ) AS kwh,
                COUNT(*) AS sample_count,
                SUM(
                    CASE
                        WHEN prev_ts IS NULL THEN 0.0
                        WHEN :max_gap_sec > 0 AND full_dt > :max_gap_sec THEN 0.0
                        ELSE raw_dt
                    END
                ) AS active_seconds
            FROM steps
            GROUP BY metric_id, bucket
            ORDER BY bucket ASC
            """
        )
        rows = (
            await db.execute(
                sql_p,
                {
                    "mids": p_mids,
                    "start": start,
                    "end": end,
                    "lookback_floor": lookback_floor,
                    "max_gap_sec": int(max_gap_sec),
                },
            )
        ).all()
        for mid, bucket, kwh, cnt, act_sec in rows:
            dev_id = mid_to_dev[int(mid)]
            power_out[dev_id][bucket] = (
                max(0.0, float(kwh or 0.0)),
                int(cnt or 0),
                max(0.0, float(act_sec or 0.0)),
            )

    return meter_out, power_out


async def _load_all_energy_power_metrics(
    db: AsyncSession,
) -> tuple[dict[uuid.UUID, DeviceMetric], dict[uuid.UUID, DeviceMetric]]:
    rows = (
        await db.execute(
            select(DeviceMetric, MiDevice)
            .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
            .join(MiAccount, MiDevice.account_id == MiAccount.id)
            .where(
                MiAccount.calibration_only.is_(False),
                DeviceMetric.value_type == "numeric",
                DeviceMetric.semantic_role.in_(["energy", "power"]),
            )
        )
    ).all()

    energy_by_dev: dict[uuid.UUID, DeviceMetric] = {}
    power_by_dev: dict[uuid.UUID, DeviceMetric] = {}

    for m, d in rows:
        if m.semantic_role == "energy":
            if "way" in m.prop_key or "alert" in m.prop_key:
                continue
            prev = energy_by_dev.get(d.id)
            if prev is None or m.prop_key == "power-consumption":
                energy_by_dev[d.id] = m
        elif m.semantic_role == "power":
            power_by_dev[d.id] = m

    return energy_by_dev, power_by_dev


async def refresh_energy_rollups(
    db: AsyncSession,
    start_dt: datetime | None = None,
    end_dt: datetime | None = None,
    max_gap_sec: int | None = None,
    full_rebuild: bool = False,
) -> dict[str, Any]:
    """Compute and upsert hourly energy rollups into energy_hourly_rollups.

    Processes large histories safely in 7-day chunks so backfills stay fast and bounded in memory.
    """
    cfg = await get_collector_config(db)
    gap_sec = cfg["energy_max_gap_sec"] if max_gap_sec is None else max(0, int(max_gap_sec))

    energy_by_dev, power_by_dev = await _load_all_energy_power_metrics(db)
    if not energy_by_dev and not power_by_dev:
        return {"hours_processed": 0, "rows_upserted": 0, "max_gap_sec": gap_sec}

    now_utc = datetime.now(timezone.utc)
    target_end = ceil_utc_hour(end_dt) if end_dt else (floor_utc_hour(now_utc) + timedelta(hours=1))

    if full_rebuild:
        await db.execute(delete(EnergyHourlyRollup))

    if start_dt is not None:
        target_start = floor_utc_hour(start_dt)
    elif full_rebuild:
        min_ts = await db.scalar(select(func.min(MetricSample.ts)))
        if not min_ts:
            await db.commit()
            return {"hours_processed": 0, "rows_upserted": 0, "max_gap_sec": gap_sec}
        target_start = floor_utc_hour(min_ts)
    else:
        existing_cnt = await db.scalar(select(func.count(EnergyHourlyRollup.bucket_hour)))
        if not existing_cnt:
            min_ts = await db.scalar(select(func.min(MetricSample.ts)))
            if not min_ts:
                return {"hours_processed": 0, "rows_upserted": 0, "max_gap_sec": gap_sec}
            target_start = floor_utc_hour(min_ts)
        else:
            # Incremental mode: refresh last 2 hours (covers previous completed hour + current hour)
            target_start = floor_utc_hour(now_utc) - timedelta(hours=2)

    if target_start >= target_end:
        return {"hours_processed": 0, "rows_upserted": 0, "max_gap_sec": gap_sec}

    total_upserted = 0
    chunk_span = timedelta(days=7)
    cursor = target_start
    now_stamp = utcnow()

    while cursor < target_end:
        chunk_end = min(target_end, cursor + chunk_span)
        meter_map, power_map = await compute_raw_hourly_energy(
            db=db,
            energy_metric_by_dev=energy_by_dev,
            power_metric_by_dev=power_by_dev,
            start=cursor,
            end=chunk_end,
            max_gap_sec=gap_sec,
            clip_to_start=False,
        )

        # Merge meter & power rows by (bucket_hour, device_id)
        all_keys: set[tuple[datetime, uuid.UUID]] = set()
        for dev_id, by_b in meter_map.items():
            for b in by_b:
                all_keys.add((b, dev_id))
        for dev_id, by_b in power_map.items():
            for b in by_b:
                all_keys.add((b, dev_id))

        rows_to_upsert: list[dict[str, Any]] = []
        for bucket_hour, dev_id in sorted(all_keys):
            m_kwh, m_cnt = meter_map.get(dev_id, {}).get(bucket_hour, (0.0, 0))
            p_kwh, p_cnt, act_sec = power_map.get(dev_id, {}).get(bucket_hour, (0.0, 0, 0.0))
            rows_to_upsert.append(
                {
                    "bucket_hour": bucket_hour,
                    "device_id": dev_id,
                    "meter_kwh": round(m_kwh, 6),
                    "power_kwh": round(p_kwh, 6),
                    "meter_samples": m_cnt,
                    "power_samples": p_cnt,
                    "active_seconds": round(act_sec, 2),
                    "updated_at": now_stamp,
                }
            )

        batch_size = 500
        for i in range(0, len(rows_to_upsert), batch_size):
            batch = rows_to_upsert[i : i + batch_size]
            stmt = pg_insert(EnergyHourlyRollup).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["bucket_hour", "device_id"],
                set_={
                    "meter_kwh": stmt.excluded.meter_kwh,
                    "power_kwh": stmt.excluded.power_kwh,
                    "meter_samples": stmt.excluded.meter_samples,
                    "power_samples": stmt.excluded.power_samples,
                    "active_seconds": stmt.excluded.active_seconds,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            await db.execute(stmt)
            total_upserted += len(batch)

        cursor = chunk_end

    await db.commit()
    hours_processed = int((target_end - target_start).total_seconds() // 3600)
    logger.info(
        "Energy hourly rollups refreshed: %d hours, %d rows (max_gap_sec=%ds, full=%s)",
        hours_processed,
        total_upserted,
        gap_sec,
        full_rebuild,
    )
    return {
        "hours_processed": hours_processed,
        "rows_upserted": total_upserted,
        "max_gap_sec": gap_sec,
    }
