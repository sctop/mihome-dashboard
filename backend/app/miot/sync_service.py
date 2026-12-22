from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_credentials, encrypt_credentials
from app.db.models import (
    DeviceMetric,
    MetricSample,
    MiAccount,
    MiDevice,
    MiHome,
    MiRoom,
    VirtualGroup,
    VirtualGroupItem,
    utcnow,
)
from app.db.notify import CHANNEL_CONFIG_CHANGED, pg_notify
from app.miot.demo_provider import (
    DemoTelemetryGenerator,
    get_demo_homes_and_devices,
    get_demo_specs_for_did,
)
from app.miot.micloud_api import MiCloudClient
from app.miot.models import MiDeviceInfo, MiHomeInfo, MiotPropertySpec, PropQueryItem
from app.miot.oauth_client import XiaomiOAuthClient
from app.miot.spec_registry import classify_device_category, spec_registry
from app.services.rollup_service import get_collector_config

logger = logging.getLogger(__name__)


async def sync_account_inventory(db: AsyncSession, account: MiAccount) -> dict[str, Any]:
    """Fetch homes, rooms, devices, and MIoT specs for a MiAccount and upsert into PostgreSQL."""
    creds = decrypt_credentials(account.encrypted_credentials)

    all_homes: list[MiHomeInfo] = []
    all_devices: list[MiDeviceInfo] = []
    detected_regions: list[str] = []

    if account.auth_type == "demo":
        detected_regions = ["cn", "sg"]
        all_homes, all_devices = get_demo_homes_and_devices()
    elif account.auth_type == "oauth2":
        client = XiaomiOAuthClient(creds)
        try:
            detected_regions = await client.detect_regions()
            for reg in detected_regions:
                homes = await client.get_homes(reg)
                all_homes.extend(homes)
                home_dids = [
                    did
                    for h in homes
                    for did in ([*h.unassigned_dids, *[d for rm in h.rooms for d in rm.dids]])
                ]
                devs = await client.get_devices(reg, dids=home_dids or None)
                all_devices.extend(devs)
            # Persist refreshed tokens if updated
            account.encrypted_credentials = encrypt_credentials(client.credentials)
            account.oauth_expires_at = client.expires_at_datetime()
        finally:
            await client.close()
    elif account.auth_type == "micloud":
        client = MiCloudClient(creds)
        try:
            detected_regions = await client.detect_regions()
            for reg in detected_regions:
                homes = await client.get_homes(reg)
                all_homes.extend(homes)
                devs = await client.get_devices(reg)
                all_devices.extend(devs)
        finally:
            await client.close()
    else:
        raise ValueError(f"Unsupported auth_type: {account.auth_type}")

    account.detected_regions = detected_regions
    if detected_regions:
        account.primary_region = detected_regions[0]
    account.status = "active"
    account.last_error = None
    account.last_synced_at = utcnow()

    # Map did -> (home_db_id, room_db_id)
    did_location: dict[tuple[str, str], tuple[uuid.UUID, uuid.UUID | None]] = {}

    # Upsert homes & rooms
    home_count = 0
    room_count = 0
    for h_info in all_homes:
        home_row = await db.scalar(
            select(MiHome).where(
                MiHome.account_id == account.id,
                MiHome.region == h_info.region,
                MiHome.mi_home_id == h_info.mi_home_id,
            )
        )
        if not home_row:
            home_row = MiHome(
                id=uuid.uuid4(),
                account_id=account.id,
                mi_home_id=h_info.mi_home_id,
                region=h_info.region,
                name=h_info.name,
            )
            db.add(home_row)
            await db.flush()
        else:
            home_row.name = h_info.name
        home_count += 1

        for u_did in h_info.unassigned_dids:
            did_location[(h_info.region, u_did)] = (home_row.id, None)

        for r_info in h_info.rooms:
            room_row = await db.scalar(
                select(MiRoom).where(
                    MiRoom.home_id == home_row.id,
                    MiRoom.mi_room_id == r_info.mi_room_id,
                )
            )
            if not room_row:
                room_row = MiRoom(
                    id=uuid.uuid4(),
                    home_id=home_row.id,
                    mi_room_id=r_info.mi_room_id,
                    name=r_info.name,
                )
                db.add(room_row)
                await db.flush()
            else:
                room_row.name = r_info.name
            room_count += 1

            for d_did in r_info.dids:
                did_location[(h_info.region, d_did)] = (home_row.id, room_row.id)

    # Upsert devices & their MIoT properties
    collector_cfg = await get_collector_config(db)
    default_poll_sec = collector_cfg["global_poll_interval_sec"]
    device_count = 0
    metric_count = 0
    for d_info in all_devices:
        loc = did_location.get((d_info.region, d_info.did))
        home_db_id = loc[0] if loc else None
        room_db_id = loc[1] if loc else None

        if account.auth_type == "demo":
            resolved_urn = d_info.spec_type
            prop_specs: list[MiotPropertySpec] = get_demo_specs_for_did(d_info.did)
        else:
            resolved_urn, prop_specs = await spec_registry.get_device_properties(
                d_info.model, d_info.spec_type
            )

        category = classify_device_category(d_info.model, resolved_urn, prop_specs)

        dev_row = await db.scalar(
            select(MiDevice).where(
                MiDevice.account_id == account.id,
                MiDevice.region == d_info.region,
                MiDevice.did == d_info.did,
            )
        )
        if not dev_row:
            dev_row = MiDevice(
                id=uuid.uuid4(),
                account_id=account.id,
                home_id=home_db_id,
                room_id=room_db_id,
                did=d_info.did,
                region=d_info.region,
                model=d_info.model,
                spec_type=resolved_urn,
                name=d_info.name,
                category=category,
                local_ip=d_info.local_ip,
                mac=d_info.mac,
                is_online=d_info.is_online,
                last_seen_at=utcnow() if d_info.is_online else None,
                poll_interval_sec=default_poll_sec,
                extra_meta=d_info.extra_meta,
            )
            db.add(dev_row)
            await db.flush()
        else:
            dev_row.home_id = home_db_id or dev_row.home_id
            dev_row.room_id = room_db_id or dev_row.room_id
            dev_row.model = d_info.model
            dev_row.spec_type = resolved_urn or dev_row.spec_type
            dev_row.name = d_info.name
            dev_row.category = category
            dev_row.local_ip = d_info.local_ip or dev_row.local_ip
            dev_row.mac = d_info.mac or dev_row.mac
            dev_row.is_online = d_info.is_online
            if d_info.is_online:
                dev_row.last_seen_at = utcnow()
        device_count += 1

        for spec in prop_specs:
            m_row = await db.scalar(
                select(DeviceMetric).where(
                    DeviceMetric.device_id == dev_row.id,
                    DeviceMetric.siid == spec.siid,
                    DeviceMetric.piid == spec.piid,
                )
            )
            if not m_row:
                m_row = DeviceMetric(
                    device_id=dev_row.id,
                    siid=spec.siid,
                    piid=spec.piid,
                    prop_key=spec.prop_key,
                    service_name=spec.service_name,
                    display_name=spec.display_name,
                    value_type=spec.value_type,
                    semantic_role=spec.semantic_role,
                    unit=spec.unit,
                    scale_factor=spec.scale_factor,
                    value_map=spec.value_map,
                    poll_enabled=spec.recommended_poll,
                    stats_enabled=True,
                    poll_interval_override=spec.recommended_interval_sec,
                )
                db.add(m_row)
            else:
                # Repair previously misclassified non-numeric roles or unit casing on re-sync
                m_row.value_type = spec.value_type
                if m_row.unit and m_row.unit.lower() == "kwh":
                    m_row.unit = "kWh"
                if (
                    spec.value_type != "numeric"
                    and m_row.semantic_role
                    in ("energy", "power", "voltage", "current", "temperature", "humidity")
                ):
                    m_row.semantic_role = spec.semantic_role
                    m_row.unit = spec.unit
                    m_row.poll_enabled = spec.recommended_poll
                elif spec.prop_key == "target-temperature" and m_row.semantic_role == "temperature":
                    m_row.semantic_role = "target_temperature"
            metric_count += 1

    await db.flush()

    # If demo account and no historical data yet, seed 24 hours of realistic history + sample virtual groups
    if account.auth_type == "demo":
        await _seed_demo_history_and_groups(db, account.id)

    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "inventory_synced", "account_id": str(account.id)})
    await db.commit()

    return {
        "regions": detected_regions,
        "homes": home_count,
        "rooms": room_count,
        "devices": device_count,
        "metrics": metric_count,
    }


async def _seed_demo_history_and_groups(db: AsyncSession, account_id: uuid.UUID) -> None:
    """Backfill 24 hours of 1-minute samples + 15 minutes of 5s samples for immediate rich charts."""
    rows = (
        await db.execute(
            select(DeviceMetric, MiDevice)
            .join(MiDevice, DeviceMetric.device_id == MiDevice.id)
            .where(MiDevice.account_id == account_id, DeviceMetric.poll_enabled.is_(True))
        )
    ).all()
    if not rows:
        return

    first_metric_id = rows[0][0].id
    existing = await db.scalar(
        select(MetricSample.ts).where(MetricSample.metric_id == first_metric_id).limit(1)
    )
    if existing is not None:
        return

    gen = DemoTelemetryGenerator()
    items = [
        PropQueryItem(
            metric_id=m.id,
            did=d.did,
            siid=m.siid,
            piid=m.piid,
            scale_factor=m.scale_factor,
            value_type=m.value_type,
        )
        for m, d in rows
    ]
    metric_by_id = {m.id: m for m, _ in rows}

    now = datetime.now(timezone.utc).replace(microsecond=0)
    # 24h at 5-min step + last 30m at 15s step (fast seed, rich charts!)
    timestamps: list[datetime] = []
    start_24h = now - timedelta(hours=24)
    cursor = start_24h
    cutoff_recent = now - timedelta(minutes=20)
    while cursor < cutoff_recent:
        timestamps.append(cursor)
        cursor += timedelta(minutes=5)
    cursor = cutoff_recent
    while cursor <= now:
        timestamps.append(cursor)
        cursor += timedelta(seconds=15)

    samples_to_insert: list[dict[str, Any]] = []
    for ts in timestamps:
        res_batch = gen.sample_batch(items, now=ts)
        for r in res_batch:
            samples_to_insert.append(
                {
                    "ts": r.ts,
                    "metric_id": r.metric_id,
                    "value_num": r.value_num,
                    "value_text": r.value_text,
                    "quality": r.quality,
                }
            )
            if ts == timestamps[-1]:
                m = metric_by_id[r.metric_id]
                m.last_value_num = r.value_num
                m.last_value_text = r.value_text
                m.last_updated_at = r.ts

    # Bulk insert in chunks
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    chunk_size = 2000
    for i in range(0, len(samples_to_insert), chunk_size):
        stmt = (
            pg_insert(MetricSample)
            .values(samples_to_insert[i : i + chunk_size])
            .on_conflict_do_nothing(index_elements=["metric_id", "ts"])
        )
        await db.execute(stmt)

    # Seed a sample virtual group ("全屋总功率") if none exist
    existing_vg = await db.scalar(select(VirtualGroup.id).limit(1))
    if existing_vg is None:
        power_metrics = [m for m, _ in rows if m.semantic_role == "power"]
        if power_metrics:
            vg = VirtualGroup(
                id=uuid.uuid4(),
                name="全屋总功率 (虚拟汇总)",
                description="自动汇总全部参与统计的功耗监测设备实时功率",
                aggregation="sum",
                semantic_role="power",
                unit="W",
            )
            db.add(vg)
            await db.flush()
            for pm in power_metrics:
                db.add(VirtualGroupItem(group_id=vg.id, metric_id=pm.id, weight=1.0))
