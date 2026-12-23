from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.core.config import get_settings
from app.db.models import DeviceMetric, MiAccount, MiDevice, MiHome
from app.db.session import get_db
from app.services.query_service import (
    query_compare_periods,
    query_energy_and_tariff,
    query_heatmap,
    query_overview_summary,
    query_share_breakdown,
    query_state_timeline,
    query_timeseries,
)

router = APIRouter(prefix="/metrics", tags=["metrics"], dependencies=[Depends(require_auth)])


def _parse_range(start: datetime | None, end: datetime | None, default_hours: int = 24) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    e = end.astimezone(timezone.utc) if end else now
    s = start.astimezone(timezone.utc) if start else (e - timedelta(hours=default_hours))
    if s >= e:
        s = e - timedelta(minutes=15)
    return s, e


def _parse_uuid_csv(raw: str | None) -> list[uuid.UUID] | None:
    if not raw:
        return None
    out: list[uuid.UUID] = []
    for part in raw.split(","):
        p = part.strip()
        if not p:
            continue
        try:
            out.append(uuid.UUID(p))
        except ValueError:
            continue
    return out or None


class TimeseriesQueryRequest(BaseModel):
    start: datetime | None = None
    end: datetime | None = None
    metric_ids: list[int] = Field(default_factory=list)
    group_ids: list[uuid.UUID] = Field(default_factory=list)
    semantic_role: str | None = None
    home_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    device_id: uuid.UUID | None = None
    granularity: str = "auto"


class CompareQueryRequest(BaseModel):
    metric_ids: list[int] = Field(default_factory=list)
    group_ids: list[uuid.UUID] = Field(default_factory=list)
    semantic_role: str | None = None
    home_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    start: datetime | None = None
    end: datetime | None = None
    compare_offset_hours: int = Field(default=24, ge=1, le=24 * 365)
    granularity: str = "auto"


class SparklineBatchRequest(BaseModel):
    metric_ids: list[int] = Field(default_factory=list)
    group_ids: list[uuid.UUID] = Field(default_factory=list)
    hours: int = Field(default=2, ge=1, le=168)


@router.get("/overview-summary")
async def get_overview_summary(
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tz_name = tz or get_settings().tz
    return await query_overview_summary(db, home_id=home_id, room_id=room_id, tz_name=tz_name)


@router.post("/timeseries")
async def post_timeseries(
    body: TimeseriesQueryRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    start, end = _parse_range(body.start, body.end, default_hours=6)
    return await query_timeseries(
        db,
        start=start,
        end=end,
        metric_ids=body.metric_ids or None,
        group_ids=body.group_ids or None,
        semantic_role=body.semantic_role,
        home_id=body.home_id,
        room_id=body.room_id,
        device_id=body.device_id,
        granularity=body.granularity,
    )


@router.post("/compare")
async def post_compare(
    body: CompareQueryRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    start, end = _parse_range(body.start, body.end, default_hours=24)
    return await query_compare_periods(
        db,
        metric_ids=body.metric_ids or None,
        group_ids=body.group_ids or None,
        semantic_role=body.semantic_role,
        home_id=body.home_id,
        room_id=body.room_id,
        start=start,
        end=end,
        compare_offset_hours=body.compare_offset_hours,
        granularity=body.granularity,
    )


@router.get("/energy")
async def get_energy(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    granularity: str = Query(default="auto"),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    s, e = _parse_range(start, end, default_hours=24)
    return await query_energy_and_tariff(
        db,
        start=s,
        end=e,
        granularity=granularity,
        home_id=home_id,
        room_id=room_id,
        device_ids=_parse_uuid_csv(device_ids),
        tz_name=tz or get_settings().tz,
    )


@router.get("/share")
async def get_share(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    group_by: str = Query(default="room"),
    semantic_role: str = Query(default="power"),
    metric_mode: str = Query(default="kwh", pattern="^(kwh|cost|live_power)$"),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    top_n: int = Query(default=0, ge=0, le=50),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    s, e = _parse_range(start, end, default_hours=24)
    return await query_share_breakdown(
        db,
        start=s,
        end=e,
        group_by=group_by,
        semantic_role=semantic_role,
        metric_mode=metric_mode,
        home_id=home_id,
        room_id=room_id,
        device_ids=_parse_uuid_csv(device_ids),
        top_n=top_n,
        tz_name=tz or get_settings().tz,
    )


@router.get("/timeline")
async def get_timeline(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    metric_ids: str | None = Query(default=None),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    only_active_or_changed: bool = Query(default=False),
    power_threshold_w: float | None = Query(default=None, gt=0.0),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    s, e = _parse_range(start, end, default_hours=24)
    mids = [int(x) for x in metric_ids.split(",") if x.strip().isdigit()] if metric_ids else None
    return await query_state_timeline(
        db,
        start=s,
        end=e,
        metric_ids=mids,
        home_id=home_id,
        room_id=room_id,
        device_id=device_id,
        device_ids=_parse_uuid_csv(device_ids),
        only_active_or_changed=only_active_or_changed,
        power_threshold_w=power_threshold_w,
    )


@router.get("/heatmap")
async def get_heatmap(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    semantic_role: str = Query(default="power"),
    metric_id: int | None = Query(default=None),
    metric_ids: str | None = Query(default=None),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    agg: str = Query(default="auto", pattern="^(auto|sum|avg|max)$"),
    dimension: str = Query(default="date_hour", pattern="^(date_hour|weekday_hour)$"),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    s, e = _parse_range(start, end, default_hours=24 * 7)
    mids = [int(x) for x in metric_ids.split(",") if x.strip().isdigit()] if metric_ids else None
    return await query_heatmap(
        db,
        start=s,
        end=e,
        semantic_role=semantic_role,
        metric_id=metric_id,
        metric_ids=mids,
        home_id=home_id,
        room_id=room_id,
        device_ids=_parse_uuid_csv(device_ids),
        tz_name=tz or get_settings().tz,
        agg=agg,
        dimension=dimension,
    )


@router.post("/sparklines")
async def get_sparklines(body: SparklineBatchRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    if not body.metric_ids and not body.group_ids:
        return {"sparklines": {}, "stats": {}}

    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=body.hours)
    out: dict[str, list[float]] = {}
    stats_out: dict[str, dict[str, float | None]] = {}

    if body.metric_ids:
        active_mids = list(
            (
                await db.scalars(
                    select(DeviceMetric.id)
                    .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
                    .join(MiAccount, MiDevice.account_id == MiAccount.id)
                    .outerjoin(MiHome, MiDevice.home_id == MiHome.id)
                    .where(
                        DeviceMetric.id.in_(body.metric_ids),
                        MiAccount.enabled.is_(True),
                        MiAccount.calibration_only.is_(False),
                        MiDevice.enabled.is_(True),
                        or_(MiHome.id.is_(None), MiHome.enabled.is_(True)),
                    )
                )
            ).all()
        )
        if active_mids:
            if body.hours <= 2:
                sql = text(
                    """
                    SELECT
                        metric_id,
                        time_bucket(INTERVAL '2 minutes', ts) AS bucket,
                        avg(value_num) AS v
                    FROM metric_samples
                    WHERE metric_id = ANY(:mids)
                      AND ts >= :start AND ts <= :end
                      AND value_num IS NOT NULL
                    GROUP BY metric_id, bucket
                    ORDER BY metric_id, bucket ASC
                    """
                )
            else:
                interval = "10 minutes" if body.hours <= 12 else ("30 minutes" if body.hours <= 48 else "2 hours")
                sql = text(
                    f"""
                    SELECT
                        metric_id,
                        time_bucket(INTERVAL '{interval}', bucket) AS b,
                        SUM(avg_val * sample_count)
                            / NULLIF(SUM(CASE WHEN avg_val IS NOT NULL THEN sample_count ELSE 0 END), 0) AS v
                    FROM metric_samples_1m
                    WHERE metric_id = ANY(:mids)
                      AND bucket >= :start AND bucket <= :end
                      AND avg_val IS NOT NULL
                    GROUP BY metric_id, b
                    ORDER BY metric_id, b ASC
                    """
                )
            rows = (await db.execute(sql, {"mids": active_mids, "start": start, "end": end})).all()
            for mid, _b, v in rows:
                if v is not None:
                    out.setdefault(str(mid), []).append(round(float(v), 2))

    if body.group_ids:
        gran = "1m" if body.hours <= 2 else ("5m" if body.hours <= 12 else "15m")
        ts_res = await query_timeseries(db, start, end, group_ids=body.group_ids, granularity=gran)
        for s in ts_res["series"]:
            gid = s.get("group_id")
            if gid:
                vals = [round(float(p["v"]), 2) for p in s["points"] if p.get("v") is not None]
                out[f"group:{gid}"] = vals

    for k, vals in out.items():
        if vals:
            stats_out[k] = {
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
                "avg": round(sum(vals) / len(vals), 2),
                "latest": vals[-1],
            }

    return {"sparklines": out, "stats": stats_out}
