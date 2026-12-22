from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppSetting, DeviceMetric, MetricSample, MiDevice, utcnow
from app.db.notify import CHANNEL_COLLECTOR_STATUS, CHANNEL_METRICS_LIVE, pg_notify
from app.miot.models import PropResult

logger = logging.getLogger(__name__)


async def persist_results_and_notify(
    session: AsyncSession,
    results: list[PropResult],
    metric_device_map: dict[int, uuid.UUID],
) -> int:
    """Bulk-insert samples into TimescaleDB, update latest metric caches, and NOTIFY web WS clients."""
    if not results:
        return 0

    rows = [
        {
            "ts": r.ts,
            "metric_id": r.metric_id,
            "value_num": r.value_num,
            "value_text": r.value_text,
            "quality": r.quality,
        }
        for r in results
    ]

    stmt = (
        pg_insert(MetricSample)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["metric_id", "ts"])
    )
    await session.execute(stmt)

    # Update latest cached values on device_metrics & online timestamps on mi_devices
    online_devices: set[uuid.UUID] = set()
    latest_ts_by_device: dict[uuid.UUID, datetime] = {}

    live_points: list[dict[str, Any]] = []
    for r in results:
        dev_id = metric_device_map.get(r.metric_id)
        if r.quality in (0, 1):
            await session.execute(
                update(DeviceMetric)
                .where(DeviceMetric.id == r.metric_id)
                .values(
                    last_value_num=r.value_num,
                    last_value_text=r.value_text,
                    last_updated_at=r.ts,
                )
            )
            if dev_id:
                online_devices.add(dev_id)
                latest_ts_by_device[dev_id] = r.ts

        live_points.append(
            {
                "m": r.metric_id,
                "d": str(dev_id) if dev_id else None,
                "ts": r.ts.isoformat(),
                "v": r.value_num,
                "t": r.value_text,
                "q": r.quality,
            }
        )

    for dev_id in online_devices:
        await session.execute(
            update(MiDevice)
            .where(MiDevice.id == dev_id)
            .values(is_online=True, last_seen_at=latest_ts_by_device[dev_id])
        )

    # Emit compact live updates over PG NOTIFY in chunks (stay well under 8000-byte PG NOTIFY limit)
    chunk_size = 40
    for i in range(0, len(live_points), chunk_size):
        await pg_notify(
            session,
            CHANNEL_METRICS_LIVE,
            {"event": "samples", "points": live_points[i : i + chunk_size]},
        )

    await session.commit()
    return len(rows)


async def publish_collector_heartbeat(
    session: AsyncSession,
    stats: dict[str, Any],
) -> None:
    payload = {
        **stats,
        "last_heartbeat_at": utcnow().isoformat(),
    }
    row = await session.get(AppSetting, "collector_heartbeat")
    if row is None:
        session.add(AppSetting(key="collector_heartbeat", value_json=payload))
    else:
        row.value_json = payload
    await pg_notify(session, CHANNEL_COLLECTOR_STATUS, {"event": "heartbeat", "status": payload})
    await session.commit()
