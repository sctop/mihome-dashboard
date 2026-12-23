from __future__ import annotations

import csv
import io
import json
import re
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import MetricSample
from app.db.session import AsyncSessionLocal
from app.services.query_service import query_energy_and_tariff, resolve_scoped_metrics

COMMON_TIMEZONES: list[str] = [
    "Asia/Shanghai",
    "Asia/Hong_Kong",
    "Asia/Taipei",
    "Asia/Tokyo",
    "Asia/Singapore",
    "UTC",
    "Europe/London",
    "Europe/Berlin",
    "America/New_York",
    "America/Los_Angeles",
    "Australia/Sydney",
]

_FIXED_TZ_RE = re.compile(r"^(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def parse_timezone(tz_name: str | None) -> tuple[tzinfo, str]:
    """Parse an IANA timezone (e.g. Asia/Shanghai) or fixed offset (e.g. UTC+8, UTC-05:30).

    Raises ValueError on invalid timezone strings so the API can return HTTP 400 clearly.
    """
    raw = (tz_name or get_settings().tz or "UTC").strip()
    if not raw:
        raw = "UTC"
    if raw.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc, "UTC"

    m = _FIXED_TZ_RE.match(raw)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        mins = int(m.group(3) or "0")
        if hours > 14 or mins >= 60:
            raise ValueError(f"无效的时区偏移量：{raw}")
        offset = timedelta(hours=hours, minutes=mins) * sign
        norm = f"UTC{'+' if sign > 0 else '-'}{hours:02d}:{mins:02d}"
        return timezone(offset), norm

    try:
        return ZoneInfo(raw), raw
    except Exception as exc:
        raise ValueError(
            f"无法识别的时区「{raw}」，请使用标准 IANA 时区（如 Asia/Shanghai、Asia/Tokyo）或 UTC+8"
        ) from exc


def format_timestamp(dt: datetime, tz: tzinfo, ts_format: str = "excel") -> str | int:
    fmt = (ts_format or "excel").lower()
    if fmt == "unix_s":
        return int(dt.timestamp())
    if fmt == "unix_ms":
        return int(round(dt.timestamp() * 1000))
    ldt = dt.astimezone(tz)
    if fmt == "iso":
        return ldt.isoformat()
    # Default: Excel-friendly local datetime string
    return ldt.strftime("%Y-%m-%d %H:%M:%S")


def format_bytes_pretty(num_bytes: int) -> str:
    n = max(0, int(num_bytes))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


async def resolve_export_bounds(
    db: AsyncSession,
    start: datetime | None,
    end: datetime | None,
    all_time: bool = False,
) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    e = end.astimezone(timezone.utc) if end else now
    if all_time:
        # Check daily CAGG first (survives raw retention) then raw samples
        earliest: datetime | None = None
        try:
            earliest_cagg = await db.scalar(text("SELECT MIN(bucket) FROM metric_samples_1d"))
            if earliest_cagg is not None:
                earliest = earliest_cagg
        except Exception:
            pass
        earliest_raw = await db.scalar(select(func.min(MetricSample.ts)))
        if earliest_raw is not None and (earliest is None or earliest_raw < earliest):
            earliest = earliest_raw
        s = earliest.astimezone(timezone.utc) if earliest else (e - timedelta(hours=24))
    else:
        s = start.astimezone(timezone.utc) if start else (e - timedelta(hours=24))

    if s >= e:
        raise ValueError("导出开始时间必须早于结束时间")
    return s, e


def _export_source_for_granularity(granularity: str) -> tuple[str, str | None]:
    g = (granularity or "1m").lower()
    mapping: dict[str, tuple[str, str | None]] = {
        "raw": ("metric_samples", None),
        "5s": ("metric_samples", "5 seconds"),
        "1m": ("metric_samples_1m", "1 minute"),
        "5m": ("metric_samples_1m", "5 minutes"),
        "15m": ("metric_samples_1m", "15 minutes"),
        "1h": ("metric_samples_1h", "1 hour"),
        "1d": ("metric_samples_1d", "1 day"),
    }
    return mapping.get(g, ("metric_samples_1m", "1 minute"))


def _build_export_sql(
    source_view: str,
    interval: str | None,
    agg: str = "avg",
    order_by_metric_first: bool = False,
) -> Any:
    """Build streaming SQL returning (ts, metric_id, val_primary, val_min, val_max, value_text)."""
    order_clause = "metric_id ASC, ts ASC" if order_by_metric_first else "ts ASC, metric_id ASC"
    agg_mode = (agg or "avg").lower()

    if source_view == "metric_samples" and interval is None:
        return text(
            f"""
            SELECT
                ts,
                metric_id,
                value_num AS val_primary,
                value_num AS val_min,
                value_num AS val_max,
                value_text
            FROM metric_samples
            WHERE metric_id = ANY(:mids)
              AND ts >= :start AND ts <= :end
            ORDER BY {order_clause}
            """
        )

    if source_view in ("metric_samples_1m", "metric_samples_1h", "metric_samples_1d"):
        direct = (
            (source_view == "metric_samples_1m" and interval == "1 minute")
            or (source_view == "metric_samples_1h" and interval == "1 hour")
            or (source_view == "metric_samples_1d" and interval == "1 day")
        )
        if direct:
            primary_expr = {
                "min": "min_val",
                "max": "max_val",
                "last": "last_val",
            }.get(agg_mode, "avg_val")
            direct_order = (
                "metric_id ASC, bucket ASC" if order_by_metric_first else "bucket ASC, metric_id ASC"
            )
            return text(
                f"""
                SELECT
                    bucket AS ts,
                    metric_id,
                    {primary_expr} AS val_primary,
                    min_val AS val_min,
                    max_val AS val_max,
                    last_text AS value_text
                FROM {source_view}
                WHERE metric_id = ANY(:mids)
                  AND bucket >= :start AND bucket <= :end
                ORDER BY {direct_order}
                """
            )

        weighted_avg = (
            "SUM(avg_val * sample_count) "
            "/ NULLIF(SUM(CASE WHEN avg_val IS NOT NULL THEN sample_count ELSE 0 END), 0)"
        )
        primary_expr = {
            "min": "MIN(min_val)",
            "max": "MAX(max_val)",
            "last": "last(last_val, bucket)",
        }.get(agg_mode, weighted_avg)
        rebucket_order = "2 ASC, 1 ASC" if order_by_metric_first else "1 ASC, 2 ASC"
        return text(
            f"""
            SELECT
                time_bucket(INTERVAL '{interval}', bucket) AS ts,
                metric_id,
                {primary_expr} AS val_primary,
                MIN(min_val) AS val_min,
                MAX(max_val) AS val_max,
                last(last_text, bucket) AS value_text
            FROM {source_view}
            WHERE metric_id = ANY(:mids)
              AND bucket >= :start AND bucket <= :end
            GROUP BY 1, 2
            ORDER BY {rebucket_order}
            """
        )

    eff_interval = interval or "5 seconds"
    primary_expr = {
        "min": "min(value_num)",
        "max": "max(value_num)",
        "last": "last(value_num, ts)",
    }.get(agg_mode, "avg(value_num)")
    raw_bucket_order = "2 ASC, 1 ASC" if order_by_metric_first else "1 ASC, 2 ASC"
    return text(
        f"""
        SELECT
            time_bucket(INTERVAL '{eff_interval}', ts) AS ts,
            metric_id,
            {primary_expr} AS val_primary,
            min(value_num) AS val_min,
            max(value_num) AS val_max,
            last(value_text, ts) AS value_text
        FROM metric_samples
        WHERE metric_id = ANY(:mids)
          AND ts >= :start AND ts <= :end
        GROUP BY 1, 2
        ORDER BY {raw_bucket_order}
        """
    )


async def estimate_telemetry_export(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None,
    home_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    export_format: str = "csv_wide",
    granularity: str = "1m",
    agg: str = "avg",
    json_layout: str = "records",
) -> dict[str, Any]:
    """Fast pre-export row count & file size estimation."""
    scoped = await resolve_scoped_metrics(
        db,
        metric_ids=metric_ids,
        home_id=home_id,
        room_id=room_id,
        only_stats_enabled=not bool(metric_ids),
    )
    mids = [m.id for m, _, _, _ in scoped]
    if not mids:
        return {
            "metric_count": 0,
            "estimated_points": 0,
            "estimated_rows": 0,
            "estimated_bytes": 0,
            "estimated_size_pretty": "0 B",
            "warning": "当前筛选条件下没有可导出的活跃指标",
            "resolved_start": start.isoformat(),
            "resolved_end": end.isoformat(),
        }

    source_view, interval = _export_source_for_granularity(granularity)
    if source_view == "metric_samples" and interval is None:
        row = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) AS pts, COUNT(DISTINCT ts) AS buckets
                    FROM metric_samples
                    WHERE metric_id = ANY(:mids) AND ts >= :start AND ts <= :end
                    """
                ),
                {"mids": mids, "start": start, "end": end},
            )
        ).first()
    elif source_view in ("metric_samples_1m", "metric_samples_1h", "metric_samples_1d"):
        direct = (
            (source_view == "metric_samples_1m" and interval == "1 minute")
            or (source_view == "metric_samples_1h" and interval == "1 hour")
            or (source_view == "metric_samples_1d" and interval == "1 day")
        )
        if direct:
            row = (
                await db.execute(
                    text(
                        f"""
                        SELECT COUNT(*) AS pts, COUNT(DISTINCT bucket) AS buckets
                        FROM {source_view}
                        WHERE metric_id = ANY(:mids) AND bucket >= :start AND bucket <= :end
                        """
                    ),
                    {"mids": mids, "start": start, "end": end},
                )
            ).first()
        else:
            row = (
                await db.execute(
                    text(
                        f"""
                        SELECT COUNT(*) AS pts, COUNT(DISTINCT b) AS buckets
                        FROM (
                            SELECT time_bucket(INTERVAL '{interval}', bucket) AS b, metric_id
                            FROM {source_view}
                            WHERE metric_id = ANY(:mids) AND bucket >= :start AND bucket <= :end
                            GROUP BY 1, 2
                        ) sub
                        """
                    ),
                    {"mids": mids, "start": start, "end": end},
                )
            ).first()
    else:
        eff_interval = interval or "5 seconds"
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT COUNT(*) AS pts, COUNT(DISTINCT b) AS buckets
                    FROM (
                        SELECT time_bucket(INTERVAL '{eff_interval}', ts) AS b, metric_id
                        FROM metric_samples
                        WHERE metric_id = ANY(:mids) AND ts >= :start AND ts <= :end
                        GROUP BY 1, 2
                    ) sub
                    """
                ),
                {"mids": mids, "start": start, "end": end},
            )
        ).first()

    est_points = int(row[0] or 0) if row else 0
    est_buckets = int(row[1] or 0) if row else 0
    is_all_agg = (agg or "avg").lower() == "all" and granularity != "raw"
    col_mult = 3 if is_all_agg else 1

    if export_format == "csv_wide":
        est_rows = est_buckets
        est_bytes = 256 + est_rows * (22 + len(mids) * 10 * col_mult)
    elif export_format == "csv_long":
        est_rows = est_points
        est_bytes = 160 + est_points * (92 + (18 if is_all_agg else 0))
    else:
        est_rows = est_points
        if json_layout == "ndjson":
            est_bytes = 512 + est_points * (135 + (28 if is_all_agg else 0))
        elif json_layout == "by_metric":
            est_bytes = 1024 + est_points * (52 + (28 if is_all_agg else 0))
        else:
            est_bytes = 1024 + est_points * (72 + (28 if is_all_agg else 0))

    warning: str | None = None
    if est_rows > 500_000:
        warning = "预计数据量超过 50 万行，将启用纯流式下载；建议选择更粗聚合粒度（如 1m/5m）或 NDJSON 格式以提升读写效率。"
    elif est_rows == 0:
        warning = "该时间范围内暂无采集样本"

    return {
        "metric_count": len(mids),
        "estimated_points": est_points,
        "estimated_rows": est_rows,
        "estimated_bytes": est_bytes,
        "estimated_size_pretty": format_bytes_pretty(est_bytes),
        "warning": warning,
        "resolved_start": start.isoformat(),
        "resolved_end": end.isoformat(),
    }


def _fmt_num(val: Any) -> float | str:
    return round(float(val), 4) if val is not None else ""


async def stream_export_csv_long(
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None,
    home_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    granularity: str = "raw",
    tz_name: str = "Asia/Shanghai",
    agg: str = "avg",
    ts_format: str = "excel",
) -> AsyncGenerator[str, None]:
    """Stream long-format (tidy) CSV using chunked server queries to avoid memory spikes."""
    tz, _ = parse_timezone(tz_name)
    source_view, interval = _export_source_for_granularity(granularity)
    is_all_agg = (agg or "avg").lower() == "all" and interval is not None

    async with AsyncSessionLocal() as db:
        scoped = await resolve_scoped_metrics(
            db,
            metric_ids=metric_ids,
            home_id=home_id,
            room_id=room_id,
            only_stats_enabled=not bool(metric_ids),
        )

    meta = {
        m.id: {
            "home": h.name if h else "",
            "room": r.name if r else "",
            "device": d.effective_name,
            "did": d.did,
            "metric": m.effective_name,
            "role": m.semantic_role,
            "unit": m.unit or "",
        }
        for m, d, h, r in scoped
    }

    buf = io.StringIO()
    writer = csv.writer(buf)
    yield "\ufeff"
    headers = ["timestamp", "home", "room", "device", "did", "metric", "semantic_role", "value"]
    if is_all_agg:
        headers.extend(["value_min", "value_max"])
    headers.extend(["value_text", "unit"])
    writer.writerow(headers)
    yield buf.getvalue()
    buf.seek(0)
    buf.truncate(0)

    mids = list(meta.keys())
    if not mids:
        return

    sql = _build_export_sql(source_view, interval, agg=agg, order_by_metric_first=False)

    async with AsyncSessionLocal() as db:
        result = await db.stream(sql, {"mids": mids, "start": start, "end": end})
        async for partition in result.partitions(1000):
            for ts, mid, vprim, vmin, vmax, vtxt in partition:
                info = meta[int(mid)]
                row_vals: list[Any] = [
                    format_timestamp(ts, tz, ts_format),
                    info["home"],
                    info["room"],
                    info["device"],
                    info["did"],
                    info["metric"],
                    info["role"],
                    _fmt_num(vprim),
                ]
                if is_all_agg:
                    row_vals.extend([_fmt_num(vmin), _fmt_num(vmax)])
                row_vals.extend([vtxt or "", info["unit"]])
                writer.writerow(row_vals)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)


async def stream_export_csv_wide(
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None,
    home_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    granularity: str = "1m",
    tz_name: str = "Asia/Shanghai",
    agg: str = "avg",
    ts_format: str = "excel",
) -> AsyncGenerator[str, None]:
    """Stream wide-format CSV (one row per timestamp bucket, one or three columns per metric)."""
    tz, _ = parse_timezone(tz_name)
    source_view, interval = _export_source_for_granularity(granularity)
    if source_view == "metric_samples" and interval is None:
        interval = "5 seconds"
    is_all_agg = (agg or "avg").lower() == "all" and (granularity or "").lower() != "raw"

    async with AsyncSessionLocal() as db:
        scoped = await resolve_scoped_metrics(
            db,
            metric_ids=metric_ids,
            home_id=home_id,
            room_id=room_id,
            only_stats_enabled=not bool(metric_ids),
        )

    ordered_mids = [m.id for m, _, _, _ in scoped]
    headers = ["timestamp"]
    for m, d, _, _ in scoped:
        unit_suffix = f" ({m.unit})" if m.unit else ""
        base_col = f"{d.effective_name} - {m.effective_name}"
        if is_all_agg:
            headers.append(f"{base_col} [avg]{unit_suffix}")
            headers.append(f"{base_col} [min]{unit_suffix}")
            headers.append(f"{base_col} [max]{unit_suffix}")
        else:
            headers.append(f"{base_col}{unit_suffix}")

    buf = io.StringIO()
    writer = csv.writer(buf)
    yield "\ufeff"
    writer.writerow(headers)
    yield buf.getvalue()
    buf.seek(0)
    buf.truncate(0)

    if not ordered_mids:
        return

    sql = _build_export_sql(source_view, interval, agg=agg, order_by_metric_first=False)

    def _emit_row(bucket: datetime, row_map: dict[int, tuple[Any, Any, Any]]) -> None:
        out_row: list[Any] = [format_timestamp(bucket, tz, ts_format)]
        for m_id in ordered_mids:
            tup = row_map.get(m_id)
            if is_all_agg:
                if tup is None:
                    out_row.extend(["", "", ""])
                else:
                    out_row.extend([tup[0], tup[1], tup[2]])
            else:
                out_row.append(tup[0] if tup is not None else "")
        writer.writerow(out_row)

    async with AsyncSessionLocal() as db:
        result = await db.stream(sql, {"mids": ordered_mids, "start": start, "end": end})
        cur_bucket: datetime | None = None
        cur_row: dict[int, tuple[Any, Any, Any]] = {}

        async for partition in result.partitions(1500):
            for bucket, mid, vprim, vmin, vmax, vtxt in partition:
                if cur_bucket is not None and bucket != cur_bucket:
                    _emit_row(cur_bucket, cur_row)
                    cur_row = {}
                cur_bucket = bucket
                primary_cell = round(float(vprim), 4) if vprim is not None else (vtxt or "")
                cur_row[int(mid)] = (primary_cell, _fmt_num(vmin), _fmt_num(vmax))

            if buf.tell() > 0:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)

        if cur_bucket is not None:
            _emit_row(cur_bucket, cur_row)
            yield buf.getvalue()


async def stream_export_json(
    start: datetime,
    end: datetime,
    metric_ids: list[int] | None,
    home_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    granularity: str = "raw",
    tz_name: str = "Asia/Shanghai",
    agg: str = "avg",
    ts_format: str = "excel",
    json_layout: str = "records",
) -> AsyncGenerator[str, None]:
    """Stream JSON export supporting records, by_metric, and NDJSON layouts in O(1) memory."""
    tz, tz_norm = parse_timezone(tz_name)
    source_view, interval = _export_source_for_granularity(granularity)
    is_all_agg = (agg or "avg").lower() == "all" and interval is not None
    layout = (json_layout or "records").lower()

    async with AsyncSessionLocal() as db:
        scoped = await resolve_scoped_metrics(
            db,
            metric_ids=metric_ids,
            home_id=home_id,
            room_id=room_id,
            only_stats_enabled=not bool(metric_ids),
        )

    metrics_meta = [
        {
            "metric_id": m.id,
            "home": h.name if h else None,
            "room": r.name if r else None,
            "device": d.effective_name,
            "did": d.did,
            "metric": m.effective_name,
            "semantic_role": m.semantic_role,
            "unit": m.unit or "",
        }
        for m, d, h, r in scoped
    ]
    meta_by_id = {m["metric_id"]: m for m in metrics_meta}
    mids = [m["metric_id"] for m in metrics_meta]

    header_meta = {
        "exported_at": format_timestamp(datetime.now(timezone.utc), tz, ts_format),
        "start": format_timestamp(start, tz, ts_format),
        "end": format_timestamp(end, tz, ts_format),
        "granularity": granularity,
        "aggregation": "raw" if interval is None else (agg or "avg").lower(),
        "timezone": tz_norm,
        "ts_format": ts_format,
        "layout": layout,
    }

    def _build_val_fields(vprim: Any, vmin: Any, vmax: Any, vtxt: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "value": round(float(vprim), 4) if vprim is not None else None,
        }
        if is_all_agg:
            fields["min"] = round(float(vmin), 4) if vmin is not None else None
            fields["max"] = round(float(vmax), 4) if vmax is not None else None
        if vtxt is not None:
            fields["text"] = vtxt
        return fields

    # 1. NDJSON streaming (one JSON line per record — optimal for huge datasets)
    if layout == "ndjson":
        yield json.dumps({"_meta": {**header_meta, "metrics": metrics_meta}}, ensure_ascii=False, separators=(",", ":")) + "\n"
        if not mids:
            return
        sql = _build_export_sql(source_view, interval, agg=agg, order_by_metric_first=False)
        async with AsyncSessionLocal() as db:
            result = await db.stream(sql, {"mids": mids, "start": start, "end": end})
            async for partition in result.partitions(1000):
                lines: list[str] = []
                for ts, mid, vprim, vmin, vmax, vtxt in partition:
                    m_info = meta_by_id.get(int(mid), {})
                    rec = {
                        "ts": format_timestamp(ts, tz, ts_format),
                        "metric_id": int(mid),
                        "device": m_info.get("device"),
                        "metric": m_info.get("metric"),
                        "unit": m_info.get("unit", ""),
                        **_build_val_fields(vprim, vmin, vmax, vtxt),
                    }
                    lines.append(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
                if lines:
                    yield "".join(lines)
        return

    # 2. Grouped by metric dictionary (streamed metric-by-metric in O(1) memory)
    if layout == "by_metric":
        header_obj = {
            **header_meta,
            "metrics": {str(m["metric_id"]): m for m in metrics_meta},
        }
        yield json.dumps(header_obj, ensure_ascii=False)[:-1] + ',"series":{'
        if not mids:
            yield "}}"
            return

        sql = _build_export_sql(source_view, interval, agg=agg, order_by_metric_first=True)
        cur_mid: int | None = None
        first_series = True
        first_pt = True
        async with AsyncSessionLocal() as db:
            result = await db.stream(sql, {"mids": mids, "start": start, "end": end})
            async for partition in result.partitions(1000):
                chunks: list[str] = []
                for ts, mid, vprim, vmin, vmax, vtxt in partition:
                    mid_i = int(mid)
                    if cur_mid != mid_i:
                        if cur_mid is not None:
                            chunks.append("]")
                        prefix = "" if first_series else ","
                        first_series = False
                        chunks.append(f'{prefix}"{mid_i}":[')
                        cur_mid = mid_i
                        first_pt = True
                    pt = {
                        "ts": format_timestamp(ts, tz, ts_format),
                        **_build_val_fields(vprim, vmin, vmax, vtxt),
                    }
                    pt_prefix = "" if first_pt else ","
                    first_pt = False
                    chunks.append(pt_prefix + json.dumps(pt, ensure_ascii=False, separators=(",", ":")))
                if chunks:
                    yield "".join(chunks)
        if cur_mid is not None:
            yield "]"
        yield "}}"
        return

    # 3. Default flat records array
    header_obj = {
        **header_meta,
        "metrics": metrics_meta,
    }
    yield json.dumps(header_obj, ensure_ascii=False)[:-1] + ',"samples":['

    if not mids:
        yield "]}"
        return

    sql = _build_export_sql(source_view, interval, agg=agg, order_by_metric_first=False)
    first = True
    async with AsyncSessionLocal() as db:
        result = await db.stream(sql, {"mids": mids, "start": start, "end": end})
        async for partition in result.partitions(1000):
            chunks: list[str] = []
            for ts, mid, vprim, vmin, vmax, vtxt in partition:
                rec = {
                    "ts": format_timestamp(ts, tz, ts_format),
                    "metric_id": int(mid),
                    **_build_val_fields(vprim, vmin, vmax, vtxt),
                }
                prefix = "" if first else ","
                first = False
                chunks.append(prefix + json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
            if chunks:
                yield "".join(chunks)

    yield "]}"


async def generate_tariff_bill_csv(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    tz_name: str = "Asia/Shanghai",
    ts_format: str = "excel",
) -> str:
    tz, _ = parse_timezone(tz_name)
    data = await query_energy_and_tariff(
        db,
        start,
        end,
        granularity="day",
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        tz_name=tz_name,
    )
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    t = data["tariff"]
    w.writerow(["MiHome Dashboard 电费账单汇总"])
    w.writerow(["电价方案", t["plan_name"], "计费模式", t["mode"]])
    w.writerow(
        [
            "统计区间",
            format_timestamp(start, tz, ts_format),
            "至",
            format_timestamp(end, tz, ts_format),
        ]
    )
    w.writerow(["总耗电量 (kWh)", t["total_kwh"], f"预估总电费 ({t['currency_symbol']})", t["total_cost"]])
    w.writerow(["基础电费", t["base_cost"], "阶梯加价", t["tier_surcharge"]])
    w.writerow([])
    w.writerow(["分时电价拆解"])
    w.writerow(["时段", "单价", "耗电量 (kWh)", f"电费 ({t['currency_symbol']})"])
    for b in t["tou_breakdown"]:
        w.writerow([b["label"], b["rate"], b["kwh"], b["cost"]])
    w.writerow([])
    w.writerow(["各设备明细"])
    w.writerow(["家庭", "房间", "设备名称", "耗电量 (kWh)", f"分摊电费 ({t['currency_symbol']})", "占比 (%)"])
    for d in data["devices"]:
        w.writerow([d["home_name"], d["room_name"], d["device_name"], d["kwh"], d["cost"], d["share_pct"]])
    return buf.getvalue()


async def generate_energy_detail_report(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    granularity: str = "hour",
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    tz_name: str = "Asia/Shanghai",
    ts_format: str = "excel",
) -> dict[str, Any]:
    """Build hourly or daily per-bucket energy & cost breakdown directly powered by hourly rollups."""
    tz, tz_norm = parse_timezone(tz_name)
    g = "day" if (granularity or "hour").lower() == "day" else "hour"
    data = await query_energy_and_tariff(
        db,
        start=start,
        end=end,
        granularity=g,
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        tz_name=tz_name,
        apply_baseline=False,
    )
    buckets = data["buckets"]
    total_kwhs = data["total_kwh_series"]
    total_costs = data["total_cost_series"]
    devices = data["devices"]
    currency = data["tariff"]["currency_symbol"]

    rows: list[dict[str, Any]] = []
    for idx, b_lbl in enumerate(buckets):
        per_dev = {d["device_name"]: d["series"][idx] for d in devices if idx < len(d["series"])}
        rows.append(
            {
                "bucket": b_lbl,
                "total_kwh": total_kwhs[idx] if idx < len(total_kwhs) else 0.0,
                "total_cost": total_costs[idx] if idx < len(total_costs) else 0.0,
                "devices": per_dev,
            }
        )

    return {
        "exported_at": format_timestamp(datetime.now(timezone.utc), tz, ts_format),
        "start": format_timestamp(start, tz, ts_format),
        "end": format_timestamp(end, tz, ts_format),
        "granularity": g,
        "timezone": tz_norm,
        "currency_symbol": currency,
        "plan_name": data["tariff"]["plan_name"],
        "device_names": [d["device_name"] for d in devices],
        "rows": rows,
    }


async def generate_energy_detail_csv(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    granularity: str = "hour",
    home_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    device_ids: list[uuid.UUID] | None = None,
    tz_name: str = "Asia/Shanghai",
    ts_format: str = "excel",
) -> str:
    report = await generate_energy_detail_report(
        db=db,
        start=start,
        end=end,
        granularity=granularity,
        home_id=home_id,
        room_id=room_id,
        device_ids=device_ids,
        tz_name=tz_name,
        ts_format=ts_format,
    )
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    dev_names = report["device_names"]
    cur = report["currency_symbol"]
    w.writerow(
        ["时间段", "总耗电量 (kWh)", f"预估电费 ({cur})"]
        + [f"{name} (kWh)" for name in dev_names]
    )
    for r in report["rows"]:
        w.writerow(
            [r["bucket"], r["total_kwh"], r["total_cost"]]
            + [r["devices"].get(name, 0.0) for name in dev_names]
        )
    return buf.getvalue()
