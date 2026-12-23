from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.core.config import get_settings
from app.db.models import MetricSample
from app.db.session import get_db
from app.services.export_service import (
    COMMON_TIMEZONES,
    estimate_telemetry_export,
    generate_energy_detail_csv,
    generate_energy_detail_report,
    generate_tariff_bill_csv,
    parse_timezone,
    resolve_export_bounds,
    stream_export_csv_long,
    stream_export_csv_wide,
    stream_export_json,
)
from app.services.query_service import query_energy_and_tariff

router = APIRouter(prefix="/exports", tags=["exports"], dependencies=[Depends(require_auth)])


@router.get("/meta")
async def get_export_meta(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Return Docker-configured default timezone, preset timezones, and available data bounds."""
    default_tz = (get_settings().tz or "Asia/Shanghai").strip() or "Asia/Shanghai"
    tz_list = list(COMMON_TIMEZONES)
    if default_tz not in tz_list:
        tz_list.insert(0, default_tz)

    earliest: datetime | None = None
    try:
        earliest_cagg = await db.scalar(text("SELECT MIN(bucket) FROM metric_samples_1d"))
        if earliest_cagg is not None:
            earliest = earliest_cagg
    except Exception:
        pass
    raw_bounds = (
        await db.execute(select(func.min(MetricSample.ts), func.max(MetricSample.ts)))
    ).first()
    if raw_bounds and raw_bounds[0] is not None:
        if earliest is None or raw_bounds[0] < earliest:
            earliest = raw_bounds[0]
    latest = raw_bounds[1] if raw_bounds else None

    return {
        "default_tz": default_tz,
        "common_timezones": tz_list,
        "earliest_ts": earliest.isoformat() if earliest else None,
        "latest_ts": latest.isoformat() if latest else None,
    }


@router.get("/estimate")
async def get_export_estimate(
    format: str = Query(default="csv_wide", pattern="^(csv_wide|csv_long|json)$"),
    granularity: str = Query(default="1m", pattern="^(raw|5s|1m|5m|15m|1h|1d)$"),
    agg: str = Query(default="avg", pattern="^(avg|min|max|last|all)$"),
    json_layout: str = Query(default="records", pattern="^(records|by_metric|ndjson)$"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    all_time: bool = Query(default=False),
    metric_ids: str | None = Query(default=None),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        if tz is not None:
            parse_timezone(tz)
        s, e = await resolve_export_bounds(db, start, end, all_time=all_time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    mids = [int(x) for x in metric_ids.split(",") if x.strip().isdigit()] if metric_ids else None
    return await estimate_telemetry_export(
        db=db,
        start=s,
        end=e,
        metric_ids=mids,
        home_id=home_id,
        room_id=room_id,
        export_format=format,
        granularity=granularity,
        agg=agg,
        json_layout=json_layout,
    )


@router.get("/data")
async def export_data(
    format: str = Query(default="csv_wide", pattern="^(csv_wide|csv_long|json)$"),
    granularity: str = Query(default="1m", pattern="^(raw|5s|1m|5m|15m|1h|1d)$"),
    agg: str = Query(default="avg", pattern="^(avg|min|max|last|all)$"),
    ts_format: str = Query(default="excel", pattern="^(excel|iso|unix_s|unix_ms)$"),
    json_layout: str = Query(default="records", pattern="^(records|by_metric|ndjson)$"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    all_time: bool = Query(default=False),
    metric_ids: str | None = Query(default=None),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    tz: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    tz_name = tz or get_settings().tz
    try:
        tz_obj, _ = parse_timezone(tz_name)
        s, e = await resolve_export_bounds(db, start, end, all_time=all_time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    mids = [int(x) for x in metric_ids.split(",") if x.strip().isdigit()] if metric_ids else None
    stamp = datetime.now(tz_obj).strftime("%Y%m%d_%H%M%S")

    if format == "json":
        gen = stream_export_json(
            s,
            e,
            mids,
            home_id,
            room_id,
            granularity=granularity,
            tz_name=tz_name,
            agg=agg,
            ts_format=ts_format,
            json_layout=json_layout,
        )
        if json_layout == "ndjson":
            return StreamingResponse(
                gen,
                media_type="application/x-ndjson; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="mihome_metrics_{stamp}.ndjson"'},
            )
        return StreamingResponse(
            gen,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="mihome_metrics_{stamp}.json"'},
        )

    if format == "csv_long":
        gen = stream_export_csv_long(
            s,
            e,
            mids,
            home_id,
            room_id,
            granularity=granularity,
            tz_name=tz_name,
            agg=agg,
            ts_format=ts_format,
        )
        return StreamingResponse(
            gen,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="mihome_long_{stamp}.csv"'},
        )

    gen = stream_export_csv_wide(
        s,
        e,
        mids,
        home_id,
        room_id,
        granularity=granularity,
        tz_name=tz_name,
        agg=agg,
        ts_format=ts_format,
    )
    return StreamingResponse(
        gen,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="mihome_wide_{stamp}.csv"'},
    )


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


@router.get("/tariff-bill")
async def export_tariff_bill(
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    all_time: bool = Query(default=False),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    tz: str | None = Query(default=None),
    ts_format: str = Query(default="excel", pattern="^(excel|iso|unix_s|unix_ms)$"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    tz_name = tz or get_settings().tz
    try:
        tz_obj, _ = parse_timezone(tz_name)
        s, e = await resolve_export_bounds(db, start, end, all_time=all_time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed_device_ids = _parse_uuid_csv(device_ids)
    stamp = datetime.now(tz_obj).strftime("%Y%m%d_%H%M%S")

    if format == "json":
        data = await query_energy_and_tariff(
            db,
            s,
            e,
            granularity="day",
            home_id=home_id,
            room_id=room_id,
            device_ids=parsed_device_ids,
            tz_name=tz_name,
        )
        return JSONResponse(
            content=data,
            headers={"Content-Disposition": f'attachment; filename="mihome_bill_{stamp}.json"'},
        )

    csv_text = await generate_tariff_bill_csv(
        db,
        s,
        e,
        home_id=home_id,
        room_id=room_id,
        device_ids=parsed_device_ids,
        tz_name=tz_name,
        ts_format=ts_format,
    )
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="mihome_bill_{stamp}.csv"'},
    )


@router.get("/energy-detail")
async def export_energy_detail(
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    granularity: str = Query(default="hour", pattern="^(hour|day)$"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    all_time: bool = Query(default=False),
    home_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    device_ids: str | None = Query(default=None),
    tz: str | None = Query(default=None),
    ts_format: str = Query(default="excel", pattern="^(excel|iso|unix_s|unix_ms)$"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Export hourly or daily per-device kWh & cost breakdown powered by energy_hourly_rollups."""
    tz_name = tz or get_settings().tz
    try:
        tz_obj, _ = parse_timezone(tz_name)
        s, e = await resolve_export_bounds(db, start, end, all_time=all_time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed_device_ids = _parse_uuid_csv(device_ids)
    stamp = datetime.now(tz_obj).strftime("%Y%m%d_%H%M%S")

    if format == "json":
        report = await generate_energy_detail_report(
            db=db,
            start=s,
            end=e,
            granularity=granularity,
            home_id=home_id,
            room_id=room_id,
            device_ids=parsed_device_ids,
            tz_name=tz_name,
            ts_format=ts_format,
        )
        return JSONResponse(
            content=report,
            headers={"Content-Disposition": f'attachment; filename="mihome_energy_{granularity}_{stamp}.json"'},
        )

    csv_text = await generate_energy_detail_csv(
        db=db,
        start=s,
        end=e,
        granularity=granularity,
        home_id=home_id,
        room_id=room_id,
        device_ids=parsed_device_ids,
        tz_name=tz_name,
        ts_format=ts_format,
    )
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="mihome_energy_{granularity}_{stamp}.csv"'},
    )
