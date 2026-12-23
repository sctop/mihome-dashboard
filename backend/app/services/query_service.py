from __future__ import annotations

import calendar
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    DeviceMetric,
    EnergyHourlyRollup,
    MiAccount,
    MiDevice,
    MiHome,
    MiRoom,
    TariffPlan,
    VirtualGroup,
)
from app.services.calibration_service import resolve_energy_baseline
from app.services.rollup_service import (
    ceil_utc_hour,
    compute_raw_hourly_energy,
    floor_utc_hour,
    get_collector_config,
)
from app.services.tariff_service import _safe_tz, calculate_tariff_cost, match_tou_rule


def choose_bucket_source(
    start: datetime,
    end: datetime,
    granularity: str = "auto",
) -> tuple[str, str]:
    """Return (source_table_or_view, pg_interval_str) using TimescaleDB real-time continuous aggregates."""
    span_sec = max(1.0, (end - start).total_seconds())
    g = (granularity or "auto").lower()

    if g == "raw":
        return "metric_samples", "raw"
    if g == "5s":
        return "metric_samples", "5 seconds"
    if g == "1m":
        return "metric_samples_1m", "1 minute"
    if g == "5m":
        return "metric_samples_1m", "5 minutes"
    if g == "15m":
        return "metric_samples_1m", "15 minutes"
    if g == "1h":
        return "metric_samples_1h", "1 hour"
    if g == "1d":
        return "metric_samples_1d", "1 day"

    # Auto mode: preserve crisp 5s resolution for short windows, route long ranges to real-time CAGGs
    if span_sec <= 2 * 3600:
        return "metric_samples", "raw"
    if span_sec <= 12 * 3600:
        return "metric_samples_1m", "1 minute"
    if span_sec <= 3 * 86400:
        return "metric_samples_1m", "5 minutes"
    if span_sec <= 14 * 86400:
        return "metric_samples_1m", "30 minutes"
    if span_sec <= 90 * 86400:
        return "metric_samples_1h", "1 hour"
    return "metric_samples_1d", "1 day"


async def resolve_scoped_metrics(
    db: AsyncSession,
    metric_ids: list[int] | None = None,
    semantic_role: str | None = None,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    only_stats_enabled: bool = True,
    only_billing_enabled: bool = False,
) -> list[tuple[DeviceMetric, MiDevice, MiHome | None, MiRoom | None]]:
    stmt = (
        select(DeviceMetric, MiDevice, MiHome, MiRoom)
        .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .outerjoin(MiRoom, MiDevice.room_id == MiRoom.id)
        .where(
            MiAccount.enabled.is_(True),
            MiAccount.calibration_only.is_(False),
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
        )
    )
    if metric_ids:
        stmt = stmt.where(DeviceMetric.id.in_(metric_ids))
    else:
        stmt = stmt.where(DeviceMetric.poll_enabled.is_(True))
        if only_stats_enabled:
            stmt = stmt.where(
                DeviceMetric.stats_enabled.is_(True),
                MiDevice.stats_enabled.is_(True),
            )
        if only_billing_enabled:
            stmt = stmt.where(MiDevice.billing_enabled.is_(True))
    if semantic_role:
        stmt = stmt.where(DeviceMetric.semantic_role == semantic_role)
    if home_id:
        stmt = stmt.where(MiDevice.home_id == home_id)
    if room_id:
        stmt = stmt.where(MiDevice.room_id == room_id)
    if device_id:
        stmt = stmt.where(MiDevice.id == device_id)
    if device_ids:
        stmt = stmt.where(MiDevice.id.in_(device_ids))

    rows = (await db.execute(stmt)).all()
    if only_stats_enabled and not metric_ids:
        filtered = []
        for m, d, h, r in rows:
            if h and not h.stats_enabled:
                continue
            if r and not r.stats_enabled:
                continue
            filtered.append((m, d, h, r))
        return filtered
    return [(m, d, h, r) for m, d, h, r in rows]


async def query_timeseries(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None = None,
    group_ids: list[uuid.UUID] | None = None,
    semantic_role: str | None = None,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    granularity: str = "auto",
) -> dict[str, Any]:
    src_view, bucket_interval = choose_bucket_source(start, end, granularity)
    series_out: list[dict[str, Any]] = []

    # 1. Direct metrics
    should_query_direct = bool(metric_ids) or not group_ids
    if should_query_direct:
        scoped = await resolve_scoped_metrics(
            db,
            metric_ids=metric_ids,
            semantic_role=semantic_role,
            home_id=home_id,
            room_id=room_id,
            device_id=device_id,
            only_stats_enabled=not bool(metric_ids or device_id),
        )
        m_ids = [m.id for m, _, _, _ in scoped]
        if m_ids:
            points_by_metric = await _fetch_metric_points(
                db, m_ids, start, end, src_view, bucket_interval
            )
            for m, d, h, r in scoped:
                pts = points_by_metric.get(m.id, [])
                vals = [p["v"] for p in pts if p["v"] is not None]
                series_out.append(
                    {
                        "id": f"metric:{m.id}",
                        "kind": "metric",
                        "metric_id": m.id,
                        "device_id": str(d.id),
                        "device_name": d.effective_name,
                        "home_name": h.name if h else None,
                        "room_name": r.name if r else None,
                        "name": f"{d.effective_name} · {m.effective_name}",
                        "metric_name": m.effective_name,
                        "semantic_role": m.semantic_role,
                        "value_type": m.value_type,
                        "unit": m.unit or "",
                        "points": pts,
                        "stats": {
                            "min": round(min(vals), 3) if vals else None,
                            "max": round(max(vals), 3) if vals else None,
                            "avg": round(sum(vals) / len(vals), 3) if vals else None,
                            "latest": vals[-1] if vals else m.last_value_num,
                        },
                    }
                )

    # 2. Virtual aggregation groups
    if group_ids:
        groups = (
            await db.scalars(
                select(VirtualGroup)
                .outerjoin(MiHome, VirtualGroup.home_id == MiHome.id)
                .options(selectinload(VirtualGroup.items))
                .where(
                    VirtualGroup.id.in_(group_ids),
                    or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
                )
            )
        ).all()
        agg_interval = "5 seconds" if bucket_interval == "raw" else bucket_interval
        for g in groups:
            pts = await _fetch_virtual_group_points(db, g, start, end, src_view, agg_interval)
            vals = [p["v"] for p in pts if p["v"] is not None]
            series_out.append(
                {
                    "id": f"group:{g.id}",
                    "kind": "virtual_group",
                    "group_id": str(g.id),
                    "name": g.name,
                    "metric_name": g.name,
                    "semantic_role": g.semantic_role,
                    "value_type": "numeric",
                    "unit": g.unit or "",
                    "points": pts,
                    "stats": {
                        "min": round(min(vals), 3) if vals else None,
                        "max": round(max(vals), 3) if vals else None,
                        "avg": round(sum(vals) / len(vals), 3) if vals else None,
                        "latest": vals[-1] if vals else None,
                    },
                }
            )

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "granularity": bucket_interval,
        "series": series_out,
    }


async def _fetch_metric_points(
    db: AsyncSession,
    metric_ids: list[int],
    start: datetime,
    end: datetime,
    source_view: str,
    bucket_interval: str,
) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)

    if source_view == "metric_samples" and bucket_interval == "raw":
        sql = text(
            """
            SELECT metric_id, ts, value_num, value_text
            FROM metric_samples
            WHERE metric_id = ANY(:mids)
              AND ts >= :start AND ts <= :end
            ORDER BY ts ASC
            """
        )
        rows = (await db.execute(sql, {"mids": metric_ids, "start": start, "end": end})).all()
        for mid, ts, vnum, vtxt in rows:
            grouped[int(mid)].append(
                {
                    "ts": ts.isoformat(),
                    "v": round(float(vnum), 4) if vnum is not None else None,
                    "t": vtxt,
                }
            )
        return grouped

    if source_view in ("metric_samples_1m", "metric_samples_1h", "metric_samples_1d"):
        direct_cagg = (
            (source_view == "metric_samples_1m" and bucket_interval == "1 minute")
            or (source_view == "metric_samples_1h" and bucket_interval == "1 hour")
            or (source_view == "metric_samples_1d" and bucket_interval == "1 day")
        )
        if direct_cagg:
            sql = text(
                f"""
                SELECT
                    metric_id,
                    bucket,
                    avg_val,
                    min_val,
                    max_val,
                    last_text AS last_txt
                FROM {source_view}
                WHERE metric_id = ANY(:mids)
                  AND bucket >= :start AND bucket <= :end
                ORDER BY bucket ASC
                """
            )
        else:
            # Sample-count weighted re-bucketing from 1m real-time CAGG (exact even if poll speed changed!)
            sql = text(
                f"""
                SELECT
                    metric_id,
                    time_bucket(INTERVAL '{bucket_interval}', bucket) AS b,
                    SUM(avg_val * sample_count)
                        / NULLIF(SUM(CASE WHEN avg_val IS NOT NULL THEN sample_count ELSE 0 END), 0) AS avg_val,
                    MIN(min_val) AS min_val,
                    MAX(max_val) AS max_val,
                    last(last_text, bucket) AS last_txt
                FROM {source_view}
                WHERE metric_id = ANY(:mids)
                  AND bucket >= :start AND bucket <= :end
                GROUP BY metric_id, b
                ORDER BY b ASC
                """
            )
    else:
        sql = text(
            f"""
            SELECT
                metric_id,
                time_bucket(INTERVAL '{bucket_interval}', ts) AS bucket,
                avg(value_num) AS avg_val,
                min(value_num) AS min_val,
                max(value_num) AS max_val,
                last(value_text, ts) AS last_txt
            FROM metric_samples
            WHERE metric_id = ANY(:mids)
              AND ts >= :start AND ts <= :end
            GROUP BY metric_id, bucket
            ORDER BY bucket ASC
            """
        )

    rows = (await db.execute(sql, {"mids": metric_ids, "start": start, "end": end})).all()
    for mid, bucket, avg_v, min_v, max_v, last_txt in rows:
        grouped[int(mid)].append(
            {
                "ts": bucket.isoformat(),
                "v": round(float(avg_v), 4) if avg_v is not None else None,
                "min": round(float(min_v), 4) if min_v is not None else None,
                "max": round(float(max_v), 4) if max_v is not None else None,
                "t": last_txt,
            }
        )
    return grouped


async def _fetch_virtual_group_points(
    db: AsyncSession,
    group: VirtualGroup,
    start: datetime,
    end: datetime,
    source_view: str,
    bucket_interval: str,
) -> list[dict[str, Any]]:
    if not group.items:
        return []
    raw_weights = {it.metric_id: float(it.weight or 1.0) for it in group.items}
    active_mids = (
        await db.scalars(
            select(DeviceMetric.id)
            .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
            .join(MiAccount, MiDevice.account_id == MiAccount.id)
            .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
            .where(
                DeviceMetric.id.in_(list(raw_weights.keys())),
                MiAccount.enabled.is_(True),
                MiAccount.calibration_only.is_(False),
                MiDevice.enabled.is_(True),
                or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
            )
        )
    ).all()
    if not active_mids:
        return []
    weights = {int(mid): raw_weights[int(mid)] for mid in active_mids}
    mids = list(weights.keys())

    if source_view in ("metric_samples_1m", "metric_samples_1h", "metric_samples_1d"):
        direct_cagg = (
            (source_view == "metric_samples_1m" and bucket_interval == "1 minute")
            or (source_view == "metric_samples_1h" and bucket_interval == "1 hour")
            or (source_view == "metric_samples_1d" and bucket_interval == "1 day")
        )
        if direct_cagg:
            sql = text(
                f"""
                SELECT bucket, metric_id, avg_val AS val
                FROM {source_view}
                WHERE metric_id = ANY(:mids)
                  AND bucket >= :start AND bucket <= :end
                  AND avg_val IS NOT NULL
                ORDER BY bucket ASC
                """
            )
        else:
            sql = text(
                f"""
                SELECT
                    time_bucket(INTERVAL '{bucket_interval}', bucket) AS b,
                    metric_id,
                    SUM(avg_val * sample_count)
                        / NULLIF(SUM(CASE WHEN avg_val IS NOT NULL THEN sample_count ELSE 0 END), 0) AS val
                FROM {source_view}
                WHERE metric_id = ANY(:mids)
                  AND bucket >= :start AND bucket <= :end
                  AND avg_val IS NOT NULL
                GROUP BY b, metric_id
                ORDER BY b ASC
                """
            )
    else:
        sql = text(
            f"""
            SELECT
                time_bucket(INTERVAL '{bucket_interval}', ts) AS bucket,
                metric_id,
                avg(value_num) AS val
            FROM metric_samples
            WHERE metric_id = ANY(:mids)
              AND ts >= :start AND ts <= :end
              AND value_num IS NOT NULL
            GROUP BY bucket, metric_id
            ORDER BY bucket ASC
            """
        )
    rows = (await db.execute(sql, {"mids": mids, "start": start, "end": end})).all()
    by_bucket: dict[datetime, list[float]] = defaultdict(list)
    for bucket, mid, val in rows:
        if val is not None:
            by_bucket[bucket].append(float(val) * weights.get(int(mid), 1.0))

    agg_fn = group.aggregation.lower()
    pts: list[dict[str, Any]] = []
    for bucket in sorted(by_bucket.keys()):
        vals = by_bucket[bucket]
        if not vals:
            continue
        if agg_fn == "avg":
            v = sum(vals) / len(vals)
        elif agg_fn == "max":
            v = max(vals)
        elif agg_fn == "min":
            v = min(vals)
        else:
            v = sum(vals)
        pts.append({"ts": bucket.isoformat(), "v": round(v, 4)})
    return pts


async def _device_hourly_kwh(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    apply_calibration: bool = True,
) -> tuple[dict[uuid.UUID, list[tuple[datetime, float]]], dict[uuid.UUID, dict[str, Any]]]:
    """Compute hourly kWh per device.

    Uses true cumulative numeric energy meters when available and advancing; automatically uses
    exact 5s trapezoidal Riemann integration of electric-power (W) for devices that either have no
    energy register or use non-cumulative incremental pulse reporting (e.g. xiaomi.plug.04 with
    power-consumption-accumulation-way = false where power-consumption stays frozen at 0.01).
    """
    explicit_devices = bool(device_ids)
    energy_scoped = await resolve_scoped_metrics(
        db,
        semantic_role="energy",
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        only_stats_enabled=not explicit_devices,
        only_billing_enabled=not explicit_devices,
    )
    power_scoped = await resolve_scoped_metrics(
        db,
        semantic_role="power",
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        only_stats_enabled=not explicit_devices,
        only_billing_enabled=not explicit_devices,
    )

    device_meta: dict[uuid.UUID, dict[str, Any]] = {}
    energy_metric_by_dev: dict[uuid.UUID, DeviceMetric] = {}
    power_metric_by_dev: dict[uuid.UUID, DeviceMetric] = {}

    for m, d, h, r in energy_scoped:
        # Guard against non-numeric or config flags ever being treated as energy counters
        if m.value_type != "numeric" or "way" in m.prop_key or "alert" in m.prop_key:
            continue
        # Prefer canonical 'power-consumption' if a device exposes multiple energy metrics
        existing = energy_metric_by_dev.get(d.id)
        if existing is None or m.prop_key == "power-consumption":
            energy_metric_by_dev[d.id] = m
        device_meta[d.id] = {
            "device_id": str(d.id),
            "device_name": d.effective_name,
            "home_id": str(h.id) if h else None,
            "home_name": h.name if h else "未分配家庭",
            "room_id": str(r.id) if r else None,
            "room_name": r.name if r else "未分配房间",
            "calc_source": "energy_meter",
            "energy_scale_factor": float(d.energy_scale_factor or 1.0),
            "energy_offset_kwh": float(d.energy_offset_kwh or 0.0),
            "energy_offset_as_of": d.energy_offset_as_of,
        }

    for m, d, h, r in power_scoped:
        if m.value_type != "numeric":
            continue
        power_metric_by_dev[d.id] = m
        device_meta.setdefault(
            d.id,
            {
                "device_id": str(d.id),
                "device_name": d.effective_name,
                "home_id": str(h.id) if h else None,
                "home_name": h.name if h else "未分配家庭",
                "room_id": str(r.id) if r else None,
                "room_name": r.name if r else "未分配房间",
                "calc_source": "power_integral",
                "energy_scale_factor": float(d.energy_scale_factor or 1.0),
                "energy_offset_kwh": float(d.energy_offset_kwh or 0.0),
                "energy_offset_as_of": d.energy_offset_as_of,
            },
        )

    # Detect devices explicitly reporting power-consumption-accumulation-way = false (non-cumulative pulse)
    non_cumulative_devs: set[uuid.UUID] = set()
    if energy_metric_by_dev:
        way_rows = (
            await db.scalars(
                select(DeviceMetric).where(
                    DeviceMetric.device_id.in_(list(energy_metric_by_dev.keys())),
                    DeviceMetric.prop_key == "power-consumption-accumulation-way",
                )
            )
        ).all()
        for wm in way_rows:
            if wm.last_value_text == "false" or wm.last_value_num == 0.0:
                non_cumulative_devs.add(wm.device_id)

    energy_hourly_by_dev: dict[uuid.UUID, list[tuple[datetime, float]]] = defaultdict(list)
    power_hourly_by_dev: dict[uuid.UUID, list[tuple[datetime, float]]] = defaultdict(list)

    eligible_energy_devs = {
        did: m for did, m in energy_metric_by_dev.items() if did not in non_cumulative_devs
    }
    all_dev_ids = list(device_meta.keys())
    if not all_dev_ids:
        return {}, device_meta

    cfg = await get_collector_config(db)
    max_gap_sec = cfg["energy_max_gap_sec"]

    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    end_excl = end_utc + timedelta(microseconds=1)
    cur_hour = floor_utc_hour(datetime.now(timezone.utc))

    # Hybrid pre-aggregated query strategy:
    # - Completed full UTC hours inside [ceil(start), min(floor(end), cur_hour)) read directly
    #   from energy_hourly_rollups (24 rows/day/device — millisecond speed over years, survives
    #   raw 5s retention deletion, immune to polling interval changes).
    # - Partial edge hours and the live in-progress current hour compute exact raw deltas/integrals.
    rollup_start = ceil_utc_hour(start_utc)
    rollup_end = min(floor_utc_hour(end_utc), cur_hour)

    meter_buckets: dict[uuid.UUID, dict[datetime, float]] = defaultdict(lambda: defaultdict(float))
    power_buckets: dict[uuid.UUID, dict[datetime, float]] = defaultdict(lambda: defaultdict(float))

    latest_rolled_hour = await db.scalar(select(func.max(EnergyHourlyRollup.bucket_hour)))

    if latest_rolled_hour is not None and rollup_start < rollup_end:
        effective_rollup_end = min(rollup_end, latest_rolled_hour + timedelta(hours=1))
        if rollup_start < effective_rollup_end:
            rollup_rows = (
                await db.scalars(
                    select(EnergyHourlyRollup)
                    .where(
                        EnergyHourlyRollup.device_id.in_(all_dev_ids),
                        EnergyHourlyRollup.bucket_hour >= rollup_start,
                        EnergyHourlyRollup.bucket_hour < effective_rollup_end,
                    )
                    .order_by(EnergyHourlyRollup.bucket_hour.asc())
                )
            ).all()
            for r in rollup_rows:
                if r.device_id in eligible_energy_devs and r.meter_kwh > 0:
                    meter_buckets[r.device_id][r.bucket_hour] += float(r.meter_kwh)
                if r.device_id in power_metric_by_dev and r.power_kwh > 0:
                    power_buckets[r.device_id][r.bucket_hour] += float(r.power_kwh)

        # 1a. Head partial hour [start_utc, rollup_start)
        if start_utc < rollup_start:
            head_m, head_p = await compute_raw_hourly_energy(
                db,
                eligible_energy_devs,
                power_metric_by_dev,
                start=start_utc,
                end=min(end_excl, rollup_start),
                max_gap_sec=max_gap_sec,
                clip_to_start=True,
            )
            for did, by_b in head_m.items():
                for b, (v, _) in by_b.items():
                    meter_buckets[did][b] += v
            for did, by_b in head_p.items():
                for b, (v, _, _) in by_b.items():
                    power_buckets[did][b] += v

        # 1b. Tail un-rolled / live current hour [tail_start, end_excl)
        tail_start = max(start_utc, effective_rollup_end if rollup_start < effective_rollup_end else rollup_start)
        if tail_start < end_excl:
            tail_m, tail_p = await compute_raw_hourly_energy(
                db,
                eligible_energy_devs,
                power_metric_by_dev,
                start=tail_start,
                end=end_excl,
                max_gap_sec=max_gap_sec,
                clip_to_start=(tail_start == start_utc and tail_start != floor_utc_hour(tail_start)),
            )
            for did, by_b in tail_m.items():
                for b, (v, _) in by_b.items():
                    meter_buckets[did][b] += v
            for did, by_b in tail_p.items():
                for b, (v, _, _) in by_b.items():
                    power_buckets[did][b] += v
    else:
        # Short sub-hour window or rollups not yet populated -> exact live computation
        raw_m, raw_p = await compute_raw_hourly_energy(
            db,
            eligible_energy_devs,
            power_metric_by_dev,
            start=start_utc,
            end=end_excl,
            max_gap_sec=max_gap_sec,
            clip_to_start=(start_utc != floor_utc_hour(start_utc)),
        )
        for did, by_b in raw_m.items():
            for b, (v, _) in by_b.items():
                meter_buckets[did][b] += v
        for did, by_b in raw_p.items():
            for b, (v, _, _) in by_b.items():
                power_buckets[did][b] += v

    for did, by_b in meter_buckets.items():
        energy_hourly_by_dev[did] = sorted(by_b.items(), key=lambda x: x[0])
    for did, by_b in power_buckets.items():
        power_hourly_by_dev[did] = sorted(by_b.items(), key=lambda x: x[0])

    # 3. Choose the best source per device:
    # Prefer true advancing cumulative energy meter; fall back to 5s trapezoidal power integral
    # whenever the energy counter is absent, non-cumulative, or frozen at 0 while power is flowing.
    hourly_by_dev: dict[uuid.UUID, list[tuple[datetime, float]]] = {}
    for dev_id in device_meta:
        e_pairs = energy_hourly_by_dev.get(dev_id, [])
        p_pairs = power_hourly_by_dev.get(dev_id, [])
        e_total = sum(v for _, v in e_pairs)
        p_total = sum(v for _, v in p_pairs)

        use_energy_meter = (
            dev_id not in non_cumulative_devs
            and e_total > 1e-6
            and (p_total <= 0.005 or e_total >= 0.25 * p_total)
        )
        if use_energy_meter:
            chosen = e_pairs
            device_meta[dev_id]["calc_source"] = "energy_meter"
        elif p_pairs:
            chosen = p_pairs
            device_meta[dev_id]["calc_source"] = "power_integral"
        else:
            chosen = e_pairs
            device_meta[dev_id]["calc_source"] = (
                "power_integral" if dev_id in power_metric_by_dev else "energy_meter"
            )

        scale = float(device_meta[dev_id].get("energy_scale_factor", 1.0)) if apply_calibration else 1.0
        if scale != 1.0:
            chosen = [(b_ts, round(v * scale, 6)) for b_ts, v in chosen]
        hourly_by_dev[dev_id] = chosen

    return hourly_by_dev, device_meta


async def resolve_tariff_plan(db: AsyncSession, home_id: uuid.UUID | None = None) -> TariffPlan | None:
    if home_id:
        plan = await db.scalar(select(TariffPlan).where(TariffPlan.home_id == home_id).limit(1))
        if plan:
            return plan
    plan = await db.scalar(select(TariffPlan).where(TariffPlan.is_default.is_(True)).limit(1))
    if plan:
        return plan
    return await db.scalar(select(TariffPlan).limit(1))


async def query_energy_and_tariff(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    granularity: str = "auto",
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    tz_name: str = "Asia/Shanghai",
    apply_baseline: bool = True,
) -> dict[str, Any]:
    hourly_by_dev, device_meta = await _device_hourly_kwh(
        db, start, end, home_id=home_id, room_id=room_id, device_ids=device_ids
    )
    plan = await resolve_tariff_plan(db, home_id=home_id)
    baseline = (
        await resolve_energy_baseline(db, home_id=home_id)
        if (apply_baseline and not room_id and not device_ids)
        else None
    )

    tz = _safe_tz(tz_name)

    span_hours = (end - start).total_seconds() / 3600.0
    g = granularity.lower()
    if g == "auto":
        g = "hour" if span_hours <= 48 else ("day" if span_hours <= 90 * 24 else "month")

    def _bucket_label(dt: datetime) -> str:
        ldt = dt.astimezone(tz)
        if g == "hour":
            return ldt.strftime("%m-%d %H:00")
        if g == "month":
            return ldt.strftime("%Y-%m")
        return ldt.strftime("%Y-%m-%d")

    all_hourly_totals: dict[datetime, float] = defaultdict(float)
    bucket_keys_order: list[str] = []
    bucket_seen: set[str] = set()
    device_bucket_kwh: dict[uuid.UUID, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    device_total_kwh: dict[uuid.UUID, float] = defaultdict(float)

    for dev_id, pairs in hourly_by_dev.items():
        for b_ts, kwh in pairs:
            all_hourly_totals[b_ts] += kwh
            lbl = _bucket_label(b_ts)
            if lbl not in bucket_seen:
                bucket_seen.add(lbl)
                bucket_keys_order.append(lbl)
            device_bucket_kwh[dev_id][lbl] += kwh
            device_total_kwh[dev_id] += kwh

    bucket_keys_order.sort()

    mode = plan.mode if plan else "flat"
    flat_rate = float(plan.flat_rate) if plan else 0.55
    tou_rules = plan.tou_rules if plan else []
    tier_rules = plan.tier_rules if plan else {}
    currency_symbol = plan.currency_symbol if plan else "¥"

    raw_local_kwh = sum(all_hourly_totals.values())
    prior_cumulative_kwh = 0.0
    calibration_info: dict[str, Any] = {
        "applied": False,
        "mode": "none",
        "source": baseline.source if baseline else "manual",
        "as_of": baseline.as_of.isoformat() if baseline else None,
        "raw_local_kwh": round(raw_local_kwh, 4),
        "base_kwh": 0.0,
        "post_as_of_kwh": round(raw_local_kwh, 4),
        "year_prior_kwh": round(float(baseline.year_prior_kwh), 4) if baseline else 0.0,
    }

    tariff_input_buckets: list[tuple[datetime, float]] = sorted(all_hourly_totals.items())

    if baseline is not None:
        local_end = end.astimezone(tz)
        local_as_of = baseline.as_of.astimezone(tz)

        if local_as_of.year == local_end.year and baseline.year_prior_kwh > 0:
            prior_cumulative_kwh = max(0.0, float(baseline.year_prior_kwh) - raw_local_kwh)
            calibration_info["mode"] = "tier_only"
            calibration_info["applied"] = True

        # Check whether baseline covers today or this month without double-counting pre-as_of samples
        use_today_base = (
            baseline.today_base_kwh > 0
            and local_as_of.date() == local_end.date()
            and start <= baseline.as_of <= end
            and span_hours <= 36.0
        )
        use_month_base = (
            not use_today_base
            and baseline.month_base_kwh > 0
            and (local_as_of.year, local_as_of.month) == (local_end.year, local_end.month)
            and start <= baseline.as_of <= end
            and span_hours > 36.0
        )

        if use_today_base or use_month_base:
            base_kwh = float(baseline.today_base_kwh if use_today_base else baseline.month_base_kwh)
            post_hourly_by_dev, _ = await _device_hourly_kwh(
                db, baseline.as_of, end, home_id=home_id, room_id=room_id
            )
            post_totals: dict[datetime, float] = defaultdict(float)
            for pairs in post_hourly_by_dev.values():
                for b_ts, kwh in pairs:
                    post_totals[b_ts] += kwh
            post_kwh = sum(post_totals.values())
            tariff_input_buckets = [(baseline.as_of, base_kwh)] + sorted(post_totals.items())
            if local_as_of.year == local_end.year and baseline.year_prior_kwh > 0:
                prior_cumulative_kwh = max(0.0, float(baseline.year_prior_kwh) - base_kwh)

            calibration_info.update(
                {
                    "applied": True,
                    "mode": "today" if use_today_base else "month",
                    "base_kwh": round(base_kwh, 4),
                    "post_as_of_kwh": round(post_kwh, 4),
                }
            )

    tariff_res = calculate_tariff_cost(
        hourly_buckets=tariff_input_buckets,
        mode=mode,
        flat_rate=flat_rate,
        tou_rules=tou_rules,
        tier_rules=tier_rules,
        currency_symbol=currency_symbol,
        tz_name=tz_name,
        prior_cumulative_kwh=prior_cumulative_kwh,
    )

    # Compute per-device cost breakdown (serialize safe meta fields)
    device_rows: list[dict[str, Any]] = []
    local_sum_kwh = sum(device_total_kwh.values())
    for dev_id, meta in device_meta.items():
        d_calc = calculate_tariff_cost(
            hourly_buckets=hourly_by_dev.get(dev_id, []),
            mode=mode,
            flat_rate=flat_rate,
            tou_rules=tou_rules,
            tier_rules=None,  # Apply tier surcharge on household total, prorate share
            currency_symbol=currency_symbol,
            tz_name=tz_name,
        )
        share_pct = (
            round((d_calc.total_kwh / local_sum_kwh) * 100.0, 2)
            if local_sum_kwh > 0
            else 0.0
        )
        prorated_surcharge = (
            tariff_res.tier_surcharge * (d_calc.total_kwh / local_sum_kwh)
            if local_sum_kwh > 0
            else 0.0
        )
        device_rows.append(
            {
                "device_id": meta["device_id"],
                "device_name": meta["device_name"],
                "home_id": meta["home_id"],
                "home_name": meta["home_name"],
                "room_id": meta["room_id"],
                "room_name": meta["room_name"],
                "calc_source": meta["calc_source"],
                "energy_scale_factor": meta["energy_scale_factor"],
                "kwh": round(d_calc.total_kwh, 4),
                "cost": round(d_calc.base_cost + prorated_surcharge, 3),
                "share_pct": share_pct,
                "series": [round(device_bucket_kwh[dev_id].get(k, 0.0), 4) for k in bucket_keys_order],
            }
        )

    device_rows.sort(key=lambda x: x["kwh"], reverse=True)

    # Compute per-bucket cost bars
    bucket_hourly_groups: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for b_ts, kwh in all_hourly_totals.items():
        bucket_hourly_groups[_bucket_label(b_ts)].append((b_ts, kwh))

    bucket_costs = []
    bucket_kwhs = []
    for lbl in bucket_keys_order:
        bc = calculate_tariff_cost(
            hourly_buckets=bucket_hourly_groups[lbl],
            mode=mode,
            flat_rate=flat_rate,
            tou_rules=tou_rules,
            tier_rules=None,
            currency_symbol=currency_symbol,
            tz_name=tz_name,
        )
        bucket_kwhs.append(round(bc.total_kwh, 4))
        bucket_costs.append(round(bc.total_cost, 3))

    # Collect all power/energy candidate devices in scope (both billing_enabled=True and False)
    # so the UI can directly let the user check/uncheck which devices participate in billing.
    cand_energy = await resolve_scoped_metrics(
        db, semantic_role="energy", home_id=home_id, room_id=room_id, only_stats_enabled=False
    )
    cand_power = await resolve_scoped_metrics(
        db, semantic_role="power", home_id=home_id, room_id=room_id, only_stats_enabled=False
    )
    cand_map: dict[uuid.UUID, dict[str, Any]] = {}
    for m, d, h, r in cand_power:
        if m.value_type != "numeric":
            continue
        cand_map[d.id] = {
            "device_id": str(d.id),
            "device_name": d.effective_name,
            "home_name": h.name if h else "未分配家庭",
            "room_name": r.name if r else "未分配房间",
            "billing_enabled": d.billing_enabled,
            "stats_enabled": d.stats_enabled,
            "is_online": d.is_online,
            "live_power_w": round(float(m.last_value_num), 2) if m.last_value_num is not None else None,
        }
    for m, d, h, r in cand_energy:
        if m.value_type != "numeric" or "way" in m.prop_key:
            continue
        cand_map.setdefault(
            d.id,
            {
                "device_id": str(d.id),
                "device_name": d.effective_name,
                "home_name": h.name if h else "未分配家庭",
                "room_name": r.name if r else "未分配房间",
                "billing_enabled": d.billing_enabled,
                "stats_enabled": d.stats_enabled,
                "is_online": d.is_online,
                "live_power_w": None,
            },
        )
    billing_candidates = sorted(
        cand_map.values(),
        key=lambda x: (not x["billing_enabled"], -(x["live_power_w"] or 0.0), x["device_name"]),
    )

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "granularity": g,
        "buckets": bucket_keys_order,
        "total_kwh_series": bucket_kwhs,
        "total_cost_series": bucket_costs,
        "devices": device_rows,
        "billing_candidates": billing_candidates,
        "calibration": calibration_info,
        "tariff": {
            "plan_name": plan.name if plan else "默认电价",
            "mode": tariff_res.mode,
            "currency_symbol": tariff_res.currency_symbol,
            "total_kwh": tariff_res.total_kwh,
            "total_cost": round(tariff_res.total_cost, 2),
            "base_cost": round(tariff_res.base_cost, 2),
            "tier_surcharge": round(tariff_res.tier_surcharge, 2),
            "tier_level": tariff_res.tier_level,
            "tou_breakdown": [
                {
                    "name": b.name,
                    "label": b.label,
                    "kwh": b.kwh,
                    "cost": round(b.cost, 2),
                    "rate": b.rate,
                }
                for b in tariff_res.tou_breakdown
            ],
        },
    }


async def query_share_breakdown(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    group_by: str = "room",
    semantic_role: str = "power",
    metric_mode: str = "kwh",
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    top_n: int = 0,
    tz_name: str = "Asia/Shanghai",
) -> dict[str, Any]:
    mode = (metric_mode or "kwh").lower()

    def _finalize_items(raw_items: list[dict[str, Any]], unit_str: str) -> dict[str, Any]:
        raw_items.sort(key=lambda x: x["value"], reverse=True)
        grand = sum(x["value"] for x in raw_items)
        if top_n > 0 and len(raw_items) > top_n:
            head = raw_items[:top_n]
            other_val = sum(x["value"] for x in raw_items[top_n:])
            if other_val > 0:
                head.append(
                    {
                        "name": "其他",
                        "value": round(other_val, 4),
                        "unit": unit_str,
                        "is_other": True,
                    }
                )
            raw_items = head
        for it in raw_items:
            it["value"] = round(float(it["value"]), 4 if unit_str == "kWh" else 2)
            it["pct"] = round((it["value"] / grand) * 100.0, 2) if grand > 0 else 0.0
        return {
            "group_by": group_by,
            "metric_mode": mode,
            "unit": unit_str,
            "total": round(grand, 4 if unit_str == "kWh" else 2),
            "items": raw_items,
        }

    if semantic_role in ("power", "energy"):
        if mode == "live_power":
            scoped = await resolve_scoped_metrics(
                db,
                semantic_role="power",
                home_id=home_id,
                room_id=room_id,
                device_ids=device_ids,
                only_stats_enabled=not bool(device_ids),
            )
            buckets: dict[str, dict[str, Any]] = {}
            for m, d, h, r in scoped:
                if m.value_type != "numeric" or m.last_value_num is None or not d.is_online:
                    continue
                val = max(0.0, float(m.last_value_num))
                if group_by == "home":
                    key = h.name if h else "未分配家庭"
                    ref = {"home_id": str(h.id) if h else None}
                elif group_by == "device":
                    key = d.effective_name
                    ref = {"device_id": str(d.id), "room_id": str(r.id) if r else None}
                else:
                    key = r.name if r else "未分配房间"
                    ref = {"room_id": str(r.id) if r else None}
                entry = buckets.setdefault(key, {"name": key, "value": 0.0, "unit": "W", **ref})
                entry["value"] += val
            return _finalize_items(list(buckets.values()), "W")

        if mode == "cost":
            en = await query_energy_and_tariff(
                db,
                start=start,
                end=end,
                granularity="day",
                home_id=home_id,
                room_id=room_id,
                device_ids=device_ids,
                tz_name=tz_name,
                apply_baseline=False,
            )
            cur = en["tariff"]["currency_symbol"]
            buckets = {}
            for d in en["devices"]:
                if group_by == "home":
                    key = d["home_name"]
                    ref = {"home_id": d["home_id"]}
                elif group_by == "device":
                    key = d["device_name"]
                    ref = {"device_id": d["device_id"], "room_id": d["room_id"]}
                else:
                    key = d["room_name"]
                    ref = {"room_id": d["room_id"]}
                entry = buckets.setdefault(key, {"name": key, "value": 0.0, "unit": cur, **ref})
                entry["value"] += float(d["cost"] or 0.0)
            return _finalize_items(list(buckets.values()), cur)

        hourly_by_dev, device_meta = await _device_hourly_kwh(
            db, start, end, home_id=home_id, room_id=room_id, device_ids=device_ids
        )
        buckets = {}
        for dev_id, pairs in hourly_by_dev.items():
            meta = device_meta[dev_id]
            if group_by == "home":
                key = meta["home_name"]
                ref = {"home_id": meta["home_id"]}
            elif group_by == "device":
                key = meta["device_name"]
                ref = {"device_id": meta["device_id"], "room_id": meta["room_id"]}
            else:
                key = meta["room_name"]
                ref = {"room_id": meta["room_id"]}
            entry = buckets.setdefault(key, {"name": key, "value": 0.0, "unit": "kWh", **ref})
            entry["value"] += sum(k for _, k in pairs)
        return _finalize_items(list(buckets.values()), "kWh")

    # Generic fallback using latest metric values
    scoped = await resolve_scoped_metrics(
        db,
        semantic_role=semantic_role,
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        only_stats_enabled=not bool(device_ids),
    )
    unit_out = scoped[0][0].unit if scoped and scoped[0][0].unit else ""
    buckets = {}
    for m, d, h, r in scoped:
        if m.last_value_num is None:
            continue
        if group_by == "home":
            key = h.name if h else "未分配家庭"
            ref = {"home_id": str(h.id) if h else None}
        elif group_by == "room":
            key = r.name if r else "未分配房间"
            ref = {"room_id": str(r.id) if r else None}
        else:
            key = d.effective_name
            ref = {"device_id": str(d.id), "room_id": str(r.id) if r else None}
        entry = buckets.setdefault(key, {"name": key, "value": 0.0, "unit": unit_out, **ref})
        entry["value"] += float(m.last_value_num)
    return _finalize_items(list(buckets.values()), unit_out)


async def query_state_timeline(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None = None,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    only_active_or_changed: bool = False,
    power_threshold_w: float | None = None,
) -> dict[str, Any]:
    base_where = [
        MiAccount.enabled.is_(True),
        MiAccount.calibration_only.is_(False),
        MiDevice.enabled.is_(True),
        or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
        DeviceMetric.poll_enabled.is_(True),
    ]
    if home_id:
        base_where.append(MiDevice.home_id == home_id)
    if room_id:
        base_where.append(MiDevice.room_id == room_id)
    if device_id:
        base_where.append(MiDevice.id == device_id)
    if device_ids:
        base_where.append(MiDevice.id.in_(device_ids))

    stmt = (
        select(DeviceMetric, MiDevice, MiRoom)
        .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .outerjoin(MiRoom, MiDevice.room_id == MiRoom.id)
        .where(*base_where)
    )
    if metric_ids:
        stmt = stmt.where(DeviceMetric.id.in_(metric_ids))
    else:
        stmt = stmt.where(DeviceMetric.value_type.in_(["boolean", "enum"]))

    scoped = (await db.execute(stmt)).all()

    # Optional virtual running-state tracks derived from power >= power_threshold_w
    power_scoped: list[Any] = []
    if power_threshold_w is not None and power_threshold_w > 0:
        p_stmt = (
            select(DeviceMetric, MiDevice, MiRoom)
            .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
            .join(MiAccount, MiDevice.account_id == MiAccount.id)
            .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
            .outerjoin(MiRoom, MiDevice.room_id == MiRoom.id)
            .where(
                *base_where,
                DeviceMetric.semantic_role == "power",
                DeviceMetric.value_type == "numeric",
            )
        )
        power_scoped = list((await db.execute(p_stmt)).all())

    if not scoped and not power_scoped:
        return {"start": start.isoformat(), "end": end.isoformat(), "tracks": []}

    span_sec = max(1.0, (end - start).total_seconds())
    state_mids = [m.id for m, _, _ in scoped]
    power_mids = [m.id for m, _, _ in power_scoped if m.id not in set(state_mids)]

    by_mid: dict[int, list[tuple[datetime, float | None, str | None]]] = defaultdict(list)

    if state_mids:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT metric_id, ts, value_num, value_text
                    FROM metric_samples
                    WHERE metric_id = ANY(:mids)
                      AND ts >= :start AND ts <= :end
                    ORDER BY metric_id, ts ASC
                    """
                ),
                {"mids": state_mids, "start": start, "end": end},
            )
        ).all()
        for mid, ts, vnum, vtxt in rows:
            by_mid[int(mid)].append((ts, vnum, vtxt))

    if power_mids:
        if span_sec > 12 * 3600:
            p_rows = (
                await db.execute(
                    text(
                        """
                        SELECT metric_id, bucket AS ts, avg_val AS value_num, NULL AS value_text
                        FROM metric_samples_1m
                        WHERE metric_id = ANY(:mids)
                          AND bucket >= :start AND bucket <= :end
                          AND avg_val IS NOT NULL
                        ORDER BY metric_id, bucket ASC
                        """
                    ),
                    {"mids": power_mids, "start": start, "end": end},
                )
            ).all()
        else:
            p_rows = (
                await db.execute(
                    text(
                        """
                        SELECT metric_id, ts, value_num, value_text
                        FROM metric_samples
                        WHERE metric_id = ANY(:mids)
                          AND ts >= :start AND ts <= :end
                          AND value_num IS NOT NULL
                        ORDER BY metric_id, ts ASC
                        """
                    ),
                    {"mids": power_mids, "start": start, "end": end},
                )
            ).all()
        for mid, ts, vnum, vtxt in p_rows:
            by_mid[int(mid)].append((ts, vnum, vtxt))

    total_sec = span_sec

    def _build_track(
        m: DeviceMetric,
        d: MiDevice,
        r: MiRoom | None,
        fmt_fn: Any,
        metric_label: str,
        role_override: str | None = None,
    ) -> dict[str, Any]:
        raw_pts = by_mid.get(m.id, [])
        segments: list[dict[str, Any]] = []
        active_sec = 0.0
        if raw_pts:
            cur_ts, cur_num, cur_txt = raw_pts[0]
            cur_code, cur_label, cur_active = fmt_fn(cur_num, cur_txt)
            seg_start = cur_ts
            for ts, vnum, vtxt in raw_pts[1:]:
                code, label, is_act = fmt_fn(vnum, vtxt)
                if code != cur_code:
                    dur = max(0.0, (ts - seg_start).total_seconds())
                    if cur_active:
                        active_sec += dur
                    segments.append(
                        {
                            "start": seg_start.isoformat(),
                            "end": ts.isoformat(),
                            "state": cur_code,
                            "label": cur_label,
                            "active": cur_active,
                            "duration_sec": round(dur, 1),
                        }
                    )
                    seg_start = ts
                    cur_code, cur_label, cur_active = code, label, is_act

            tail_end = min(end, raw_pts[-1][0] + timedelta(seconds=60))
            dur = max(0.0, (tail_end - seg_start).total_seconds())
            if cur_active:
                active_sec += dur
            segments.append(
                {
                    "start": seg_start.isoformat(),
                    "end": tail_end.isoformat(),
                    "state": cur_code,
                    "label": cur_label,
                    "active": cur_active,
                    "duration_sec": round(dur, 1),
                }
            )

        return {
            "metric_id": m.id,
            "device_id": str(d.id),
            "device_name": d.effective_name,
            "room_name": r.name if r else None,
            "metric_name": metric_label,
            "semantic_role": role_override or m.semantic_role,
            "active_sec": round(active_sec, 1),
            "active_pct": round(min(100.0, (active_sec / total_sec) * 100.0), 1),
            "transitions": max(0, len(segments) - 1),
            "segments": segments,
        }

    tracks: list[dict[str, Any]] = []
    for m, d, r in scoped:
        def _fmt_state(vnum: float | None, vtxt: str | None, metric: DeviceMetric = m) -> tuple[str, str, bool]:
            if metric.value_type == "boolean":
                is_on = (vnum is not None and vnum >= 0.5) or (str(vtxt).lower() in ("true", "1", "on"))
                if metric.semantic_role == "contact_state":
                    return ("open" if is_on else "closed"), ("开启" if is_on else "关闭"), is_on
                if metric.semantic_role == "motion_state":
                    return ("detected" if is_on else "clear"), ("有人" if is_on else "无人"), is_on
                return ("on" if is_on else "off"), ("运行" if is_on else "关闭"), is_on
            key = str(int(vnum)) if vnum is not None and float(vnum).is_integer() else str(vtxt or "")
            label = (metric.value_map or {}).get(key, key)
            return key, str(label), key not in ("0", "off", "false", "")

        tracks.append(_build_track(m, d, r, _fmt_state, m.effective_name))

    if power_threshold_w is not None and power_threshold_w > 0:
        thresh = float(power_threshold_w)
        for m, d, r in power_scoped:
            def _fmt_power(vnum: float | None, _vtxt: str | None, th: float = thresh) -> tuple[str, str, bool]:
                is_run = vnum is not None and float(vnum) >= th
                return (
                    ("running" if is_run else "standby"),
                    (f"负载运行 (≥{th:g}W)" if is_run else "待机"),
                    is_run,
                )

            tracks.append(
                _build_track(
                    m,
                    d,
                    r,
                    _fmt_power,
                    f"功率负载 ≥{thresh:g}W",
                    role_override="power_load_state",
                )
            )

    if only_active_or_changed:
        tracks = [t for t in tracks if t["transitions"] > 0 or t["active_sec"] > 0]

    return {"start": start.isoformat(), "end": end.isoformat(), "tracks": tracks}


async def query_heatmap(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    semantic_role: str = "power",
    metric_id: int | None = None,
    metric_ids: list[int] | None = None,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    tz_name: str = "Asia/Shanghai",
    agg: str = "auto",
    dimension: str = "date_hour",
) -> dict[str, Any]:
    tz = _safe_tz(tz_name)
    dim = "weekday_hour" if (dimension or "").lower() == "weekday_hour" else "date_hour"

    explicit_mids: list[int] = []
    if metric_ids:
        explicit_mids.extend(metric_ids)
    if metric_id and metric_id not in explicit_mids:
        explicit_mids.append(metric_id)

    matched_device_ids: list[str] = []
    if explicit_mids:
        matched_rows = (
            await db.scalars(
                select(DeviceMetric)
                .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
                .join(MiAccount, MiDevice.account_id == MiAccount.id)
                .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
                .where(
                    DeviceMetric.id.in_(explicit_mids),
                    MiAccount.enabled.is_(True),
                    MiAccount.calibration_only.is_(False),
                    MiDevice.enabled.is_(True),
                    or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
                )
            )
        ).all()
        mids = [m.id for m in matched_rows]
        matched_device_ids = sorted({str(m.device_id) for m in matched_rows})
        unit = next((m.unit for m in matched_rows if m.unit), "")
        all_power = bool(matched_rows) and all(m.semantic_role == "power" for m in matched_rows)
        default_agg = "sum" if (all_power and len(matched_rows) > 1) else "avg"
    else:
        scoped = await resolve_scoped_metrics(
            db,
            semantic_role=semantic_role,
            home_id=home_id,
            room_id=room_id,
            device_ids=device_ids,
            only_stats_enabled=not bool(device_ids),
        )
        mids = [m.id for m, _, _, _ in scoped]
        matched_device_ids = sorted({str(d.id) for _, d, _, _ in scoped})
        unit = next((m.unit for m, _, _, _ in scoped if m.unit), None) or (
            "W" if semantic_role == "power" else ""
        )
        default_agg = "sum" if semantic_role == "power" else "avg"

    agg_mode = default_agg if (agg or "auto").lower() == "auto" else (agg or "avg").lower()
    col_name = "max_val" if agg_mode == "max" else "avg_val"
    weekday_labels = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    if not mids:
        empty_y = weekday_labels if dim == "weekday_hour" else []
        return {
            "dates": empty_y,
            "y_labels": empty_y,
            "dimension": dim,
            "agg": agg_mode,
            "hours": list(range(24)),
            "cells": [],
            "min": 0,
            "max": 0,
            "unit": unit,
            "metric_count": 0,
            "device_ids": [],
        }

    sql = text(
        f"""
        SELECT
            bucket,
            metric_id,
            {col_name} AS v
        FROM metric_samples_1h
        WHERE metric_id = ANY(:mids)
          AND bucket >= :start AND bucket <= :end
          AND {col_name} IS NOT NULL
        ORDER BY bucket ASC
        """
    )
    rows = (await db.execute(sql, {"mids": mids, "start": start, "end": end})).all()
    bucket_vals: dict[datetime, list[float]] = defaultdict(list)
    for b, _mid, val in rows:
        bucket_vals[b].append(float(val))

    cells: list[list[Any]] = []
    flat_vals: list[float] = []

    if dim == "weekday_hour":
        cell_map_wd: dict[tuple[int, int], list[float]] = defaultdict(list)
        for b, vals in bucket_vals.items():
            ldt = b.astimezone(tz)
            v = (
                sum(vals)
                if agg_mode == "sum"
                else (max(vals) if agg_mode == "max" else sum(vals) / len(vals))
            )
            cell_map_wd[(ldt.weekday(), ldt.hour)].append(v)

        for (wd, hr), vs in cell_map_wd.items():
            val = round(max(vs) if agg_mode == "max" else (sum(vs) / len(vs)), 2)
            flat_vals.append(val)
            cells.append([hr, wd, val])

        return {
            "dates": weekday_labels,
            "y_labels": weekday_labels,
            "dimension": dim,
            "agg": agg_mode,
            "hours": list(range(24)),
            "cells": cells,
            "min": min(flat_vals) if flat_vals else 0,
            "max": max(flat_vals) if flat_vals else 0,
            "unit": unit,
            "metric_count": len(mids),
            "device_ids": matched_device_ids,
        }

    cell_map: dict[tuple[str, int], list[float]] = defaultdict(list)
    dates_set: set[str] = set()
    for b, vals in bucket_vals.items():
        ldt = b.astimezone(tz)
        d_str = ldt.strftime("%Y-%m-%d")
        dates_set.add(d_str)
        v = (
            sum(vals)
            if agg_mode == "sum"
            else (max(vals) if agg_mode == "max" else sum(vals) / len(vals))
        )
        cell_map[(d_str, ldt.hour)].append(v)

    dates = sorted(dates_set)
    date_idx = {d: i for i, d in enumerate(dates)}
    for (d_str, hr), vs in cell_map.items():
        val = round(max(vs) if agg_mode == "max" else (sum(vs) / len(vs)), 2)
        flat_vals.append(val)
        cells.append([hr, date_idx[d_str], val])

    return {
        "dates": dates,
        "y_labels": dates,
        "dimension": dim,
        "agg": agg_mode,
        "hours": list(range(24)),
        "cells": cells,
        "min": min(flat_vals) if flat_vals else 0,
        "max": max(flat_vals) if flat_vals else 0,
        "unit": unit,
        "metric_count": len(mids),
        "device_ids": matched_device_ids,
    }


async def query_compare_periods(
    db: AsyncSession,
    metric_ids: list[int] | None,
    start: datetime,
    end: datetime,
    compare_offset_hours: int = 24,
    granularity: str = "auto",
    group_ids: list[uuid.UUID] | None = None,
    semantic_role: str | None = None,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    delta = timedelta(hours=compare_offset_hours)
    current = await query_timeseries(
        db,
        start,
        end,
        metric_ids=metric_ids or None,
        group_ids=group_ids or None,
        semantic_role=semantic_role,
        home_id=home_id,
        room_id=room_id,
        granularity=granularity,
    )
    previous = await query_timeseries(
        db,
        start - delta,
        end - delta,
        metric_ids=metric_ids or None,
        group_ids=group_ids or None,
        semantic_role=semantic_role,
        home_id=home_id,
        room_id=room_id,
        granularity=granularity,
    )
    # Shift previous timestamps forward by delta so they overlay cleanly on the same X-axis
    for s in previous["series"]:
        shifted_pts = []
        for p in s["points"]:
            orig_dt = datetime.fromisoformat(p["ts"])
            shifted_pts.append({**p, "orig_ts": p["ts"], "ts": (orig_dt + delta).isoformat()})
        s["points"] = shifted_pts
        s["is_comparison"] = True
        s["name"] = f"{s['name']} (对比前 {compare_offset_hours}h)"
        s["id"] = f"{s['id']}:prev"

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "compare_offset_hours": compare_offset_hours,
        "current_series": current["series"],
        "previous_series": previous["series"],
    }


async def query_overview_summary(
    db: AsyncSession,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    tz_name: str = "Asia/Shanghai",
) -> dict[str, Any]:
    tz = _safe_tz(tz_name)

    now = datetime.now(timezone.utc)
    local_now = now.astimezone(tz)
    today_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    # Current total live power across stats-enabled devices
    power_scoped = await resolve_scoped_metrics(
        db, semantic_role="power", home_id=home_id, room_id=room_id, only_stats_enabled=True
    )
    current_power_w = sum(
        float(m.last_value_num or 0.0)
        for m, d, _, _ in power_scoped
        if d.is_online and m.last_value_num is not None
    )

    # Device counts (only active, non-calibration-only accounts, enabled homes, and enabled devices)
    dev_stmt = (
        select(MiDevice)
        .join(MiAccount, MiDevice.account_id == MiAccount.id)
        .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
        .where(
            MiAccount.enabled.is_(True),
            MiAccount.calibration_only.is_(False),
            MiDevice.enabled.is_(True),
            or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
        )
    )
    if home_id:
        dev_stmt = dev_stmt.where(MiDevice.home_id == home_id)
    if room_id:
        dev_stmt = dev_stmt.where(MiDevice.room_id == room_id)
    all_devs = (await db.scalars(dev_stmt)).all()
    total_devices = len(all_devs)
    online_devices = sum(1 for d in all_devs if d.is_online)
    polling_devices = sum(1 for d in all_devs if d.poll_enabled)

    # Today & Month energy/tariff
    today_energy = await query_energy_and_tariff(
        db, today_start, now, granularity="hour", home_id=home_id, room_id=room_id, tz_name=tz_name
    )
    month_energy = await query_energy_and_tariff(
        db, month_start, now, granularity="day", home_id=home_id, room_id=room_id, tz_name=tz_name
    )

    # Active tariff intelligence: current TOU rate, tier remaining quota, monthly projection
    plan = await resolve_tariff_plan(db, home_id=home_id)
    cur_tou_label = "标准"
    cur_tou_rate = float(plan.flat_rate) if plan else 0.55
    if plan and plan.mode in ("tou", "tou_tiered") and plan.tou_rules:
        _, cur_tou_label, cur_tou_rate = match_tou_rule(local_now, plan.tou_rules, cur_tou_rate)

    month_kwh = float(month_energy["tariff"]["total_kwh"] or 0.0)
    month_cost = float(month_energy["tariff"]["total_cost"] or 0.0)
    days_in_month = calendar.monthrange(local_now.year, local_now.month)[1]
    elapsed_days = max(1.0 / 24.0, (now - month_start).total_seconds() / 86400.0)
    proj_factor = days_in_month / elapsed_days if elapsed_days < days_in_month else 1.0
    month_projected_kwh = round(month_kwh * proj_factor, 2)
    month_projected_cost = round(month_cost * proj_factor, 2)

    # Tier progress calculation
    tier_level = int(month_energy["tariff"].get("tier_level") or 1)
    tier_label = f"第{tier_level}档"
    tier_next_remaining_kwh: float | None = None
    tier_period = "yearly"
    if plan and plan.mode in ("tiered", "tou_tiered") and isinstance(plan.tier_rules, dict):
        tier_period = str(plan.tier_rules.get("period") or "yearly")
        tiers = plan.tier_rules.get("tiers") or []
        cal = month_energy.get("calibration") or {}
        cum_for_tier = (
            max(month_kwh, float(cal.get("year_prior_kwh") or 0.0))
            if tier_period == "yearly"
            else month_kwh
        )
        if 1 <= tier_level <= len(tiers):
            cur_t = tiers[tier_level - 1]
            tier_label = str(cur_t.get("label") or tier_label)
            upto = cur_t.get("upto_kwh")
            if upto is not None:
                tier_next_remaining_kwh = round(max(0.0, float(upto) - cum_for_tier), 1)

    # Average indoor temperature & humidity
    temp_scoped = await resolve_scoped_metrics(
        db, semantic_role="temperature", home_id=home_id, room_id=room_id, only_stats_enabled=True
    )
    humi_scoped = await resolve_scoped_metrics(
        db, semantic_role="humidity", home_id=home_id, room_id=room_id, only_stats_enabled=True
    )
    temps = [float(m.last_value_num) for m, _, _, _ in temp_scoped if m.last_value_num is not None]
    humis = [float(m.last_value_num) for m, _, _, _ in humi_scoped if m.last_value_num is not None]

    return {
        "ts": now.isoformat(),
        "current_power_w": round(current_power_w, 2),
        "total_devices": total_devices,
        "online_devices": online_devices,
        "polling_devices": polling_devices,
        "avg_temperature": round(sum(temps) / len(temps), 1) if temps else None,
        "avg_humidity": round(sum(humis) / len(humis), 1) if humis else None,
        "today_kwh": today_energy["tariff"]["total_kwh"],
        "today_cost": today_energy["tariff"]["total_cost"],
        "month_kwh": month_kwh,
        "month_cost": month_cost,
        "month_projected_kwh": month_projected_kwh,
        "month_projected_cost": month_projected_cost,
        "currency_symbol": today_energy["tariff"]["currency_symbol"],
        "plan_name": today_energy["tariff"]["plan_name"],
        "tariff_mode": today_energy["tariff"]["mode"],
        "current_tou_label": cur_tou_label,
        "current_tou_rate": round(cur_tou_rate, 4),
        "tier_level": tier_level,
        "tier_label": tier_label,
        "tier_period": tier_period,
        "tier_next_remaining_kwh": tier_next_remaining_kwh,
        "today_tou_breakdown": today_energy["tariff"]["tou_breakdown"],
        "calibration": today_energy.get("calibration"),
    }
