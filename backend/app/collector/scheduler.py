from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import decrypt_credentials, encrypt_credentials
from app.db.models import MiAccount, MiDevice, MiHome, MiRoom
from app.db.session import AsyncSessionLocal
from app.miot.demo_provider import demo_generator
from app.miot.micloud_api import MiCloudClient
from app.miot.models import (
    MiAuthExpiredError,
    MiRateLimitError,
    PropQueryItem,
    PropResult,
)
from app.miot.mqtt_client import XiaomiCloudMqttSubscriber
from app.miot.oauth_client import XiaomiOAuthClient
from app.collector.writer import persist_results_and_notify, publish_collector_heartbeat
from app.services.rollup_service import get_collector_config, refresh_energy_rollups

logger = logging.getLogger(__name__)


@dataclass
class ScheduledMetric:
    metric_id: int
    account_id: uuid.UUID
    device_id: uuid.UUID
    did: str
    region: str
    siid: int
    piid: int
    scale_factor: float
    value_type: str
    interval_sec: int
    next_due: float = 0.0


class CollectorScheduler:
    """High-frequency (5s default) batched MIoT poller + OAuth MQTT event receiver."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._stop_event = asyncio.Event()
        self._reload_requested = asyncio.Event()

        self._accounts: dict[uuid.UUID, MiAccount] = {}
        self._oauth_clients: dict[uuid.UUID, XiaomiOAuthClient] = {}
        self._micloud_clients: dict[uuid.UUID, MiCloudClient] = {}
        self._mqtt_subscribers: list[XiaomiCloudMqttSubscriber] = []

        self._metrics: list[ScheduledMetric] = []
        self._metric_by_key: dict[tuple[str, int, int], ScheduledMetric] = {}
        self._metric_device_map: dict[int, uuid.UUID] = {}

        # Rate-limit exponential backoff per (account_id, region)
        self._backoff_sec: dict[tuple[uuid.UUID, str], float] = {}
        self._backoff_until: dict[tuple[uuid.UUID, str], float] = {}

        # Incoming real-time MQTT queue
        self._mqtt_queue: asyncio.Queue[PropResult] = asyncio.Queue(maxsize=5000)

        # Health telemetry
        self._total_batches = 0
        self._total_samples = 0
        self._total_errors = 0
        self._last_cycle_ms = 0.0
        self._last_heartbeat = 0.0
        self._last_calibration_check = 0.0
        self._last_rollup_refresh = 0.0
        self._global_poll_interval_sec = max(2, self.settings.default_poll_interval_sec)

    def request_reload(self) -> None:
        self._reload_requested.set()

    def stop(self) -> None:
        self._stop_event.set()

    async def close_clients(self) -> None:
        for sub in self._mqtt_subscribers:
            sub.stop()
        self._mqtt_subscribers.clear()

        for c in self._oauth_clients.values():
            await c.close()
        self._oauth_clients.clear()

        for c in self._micloud_clients.values():
            await c.close()
        self._micloud_clients.clear()

    async def reload_config(self) -> None:
        self._reload_requested.clear()
        await self.close_clients()

        async with AsyncSessionLocal() as session:
            collector_cfg = await get_collector_config(session)
            accounts = (
                await session.scalars(
                    select(MiAccount).where(
                        MiAccount.enabled.is_(True),
                        MiAccount.calibration_only.is_(False),
                    )
                )
            ).all()

            homes_map = {
                h.id: h
                for h in (await session.scalars(select(MiHome))).all()
            }
            rooms_map = {
                r.id: r
                for r in (await session.scalars(select(MiRoom))).all()
            }
            devices = (
                await session.scalars(
                    select(MiDevice)
                    .options(selectinload(MiDevice.metrics))
                    .where(MiDevice.enabled.is_(True), MiDevice.poll_enabled.is_(True))
                )
            ).all()

        self._accounts = {a.id: a for a in accounts}
        self._global_poll_interval_sec = max(2, int(collector_cfg["global_poll_interval_sec"]))
        scheduled: list[ScheduledMetric] = []
        by_key: dict[tuple[str, int, int], ScheduledMetric] = {}
        dev_map: dict[int, uuid.UUID] = {}
        dids_by_account_region: dict[tuple[uuid.UUID, str], list[str]] = defaultdict(list)

        now = time.monotonic()
        default_int = self._global_poll_interval_sec

        for dev in devices:
            acc = self._accounts.get(dev.account_id)
            if not acc or acc.status == "auth_expired":
                continue
            home = homes_map.get(dev.home_id) if dev.home_id else None
            if home and (not home.enabled or not home.poll_enabled):
                continue
            room = rooms_map.get(dev.room_id) if dev.room_id else None
            if room and not room.poll_enabled:
                continue

            has_active_metric = False
            for m in dev.metrics:
                if not m.poll_enabled:
                    continue
                interval = max(2, int(m.poll_interval_override or dev.poll_interval_sec or default_int))
                sm = ScheduledMetric(
                    metric_id=m.id,
                    account_id=dev.account_id,
                    device_id=dev.id,
                    did=dev.did,
                    region=dev.region,
                    siid=m.siid,
                    piid=m.piid,
                    scale_factor=float(m.scale_factor or 1.0),
                    value_type=m.value_type,
                    interval_sec=interval,
                    next_due=now,
                )
                scheduled.append(sm)
                by_key[(dev.did, m.siid, m.piid)] = sm
                dev_map[m.id] = dev.id
                has_active_metric = True

            if has_active_metric:
                dids_by_account_region[(dev.account_id, dev.region)].append(dev.did)

        self._metrics = scheduled
        self._metric_by_key = by_key
        self._metric_device_map = dev_map

        # Build protocol clients + MQTT subscribers for OAuth2 accounts
        loop = asyncio.get_running_loop()
        for acc in accounts:
            if acc.status == "auth_expired" or acc.auth_type == "demo":
                continue
            try:
                creds = decrypt_credentials(acc.encrypted_credentials)
            except Exception as exc:
                logger.error("Failed decrypting account %s (%s): %s", acc.label, acc.id, exc)
                continue

            if acc.auth_type == "oauth2":
                client = XiaomiOAuthClient(creds)
                self._oauth_clients[acc.id] = client
                if acc.mqtt_enabled:
                    for reg in (acc.detected_regions or [acc.primary_region]):
                        dids = dids_by_account_region.get((acc.id, reg), [])
                        if dids:
                            sub = XiaomiCloudMqttSubscriber(
                                account_id=str(acc.id),
                                region=reg,
                                oauth_client_id=client.client_id,
                                access_token=client.access_token,
                                device_id=client.device_id,
                                dids=dids,
                                loop=loop,
                                on_property_event=self._handle_mqtt_event,
                            )
                            sub.start()
                            self._mqtt_subscribers.append(sub)
            elif acc.auth_type == "micloud":
                self._micloud_clients[acc.id] = MiCloudClient(creds)

        logger.info(
            "Collector loaded %d accounts, %d active metrics, %d MQTT streams",
            len(self._accounts),
            len(self._metrics),
            len(self._mqtt_subscribers),
        )

    def _handle_mqtt_event(
        self,
        did: str,
        siid: int,
        piid: int,
        value: Any,
        ts: datetime,
    ) -> None:
        sm = self._metric_by_key.get((did, siid, piid))
        if not sm:
            return
        val_num: float | None = None
        val_text: str | None = None
        if isinstance(value, bool):
            val_num = 1.0 if value else 0.0
            val_text = "true" if value else "false"
        elif isinstance(value, (int, float)):
            val_num = float(value) * sm.scale_factor
            val_text = str(val_num)
        elif value is not None:
            val_text = str(value)
            try:
                val_num = float(value) * sm.scale_factor
            except (ValueError, TypeError):
                pass
        res = PropResult(
            metric_id=sm.metric_id,
            did=did,
            siid=siid,
            piid=piid,
            ts=ts,
            value_num=val_num,
            value_text=val_text,
            quality=1,
            code=0,
        )
        try:
            self._mqtt_queue.put_nowait(res)
        except asyncio.QueueFull:
            pass

    async def run_forever(self) -> None:
        await self.reload_config()
        # Ensure hourly energy rollups are backfilled on boot
        await self._refresh_energy_rollups()
        self._last_rollup_refresh = time.monotonic()

        while not self._stop_event.is_set():
            if self._reload_requested.is_set():
                await self.reload_config()

            cycle_start = time.monotonic()
            results: list[PropResult] = []

            # 1. Drain any real-time MQTT events
            while not self._mqtt_queue.empty() and len(results) < 500:
                try:
                    results.append(self._mqtt_queue.get_nowait())
                except asyncio.QueueEmpty:
                    break

            # 2. Gather due scheduled metrics grouped by (account_id, region)
            now = time.monotonic()
            buckets: dict[tuple[uuid.UUID, str], list[ScheduledMetric]] = defaultdict(list)
            for sm in self._metrics:
                if now >= sm.next_due:
                    bkey = (sm.account_id, sm.region)
                    if now < self._backoff_until.get(bkey, 0.0):
                        continue
                    buckets[bkey].append(sm)

            if buckets:
                tasks = [
                    self._poll_bucket(account_id, region, items)
                    for (account_id, region), items in buckets.items()
                ]
                bucket_outputs = await asyncio.gather(*tasks, return_exceptions=True)
                for out in bucket_outputs:
                    if isinstance(out, list):
                        results.extend(out)
                    elif isinstance(out, Exception):
                        logger.warning("Bucket poll error: %s", out)

            if results:
                try:
                    async with AsyncSessionLocal() as session:
                        written = await persist_results_and_notify(
                            session, results, self._metric_device_map
                        )
                        self._total_samples += written
                except Exception:
                    self._total_errors += 1
                    logger.exception("Failed persisting metric batch")

                self._last_cycle_ms = round((time.monotonic() - cycle_start) * 1000.0, 1)

            # 3. Publish collector heartbeat every 5 seconds
            if time.monotonic() - self._last_heartbeat >= 5.0:
                self._last_heartbeat = time.monotonic()
                await self._emit_heartbeat()

            # 4. Refresh hourly energy rollups every 60s (fast 2-hour incremental window)
            if time.monotonic() - self._last_rollup_refresh >= 60.0:
                self._last_rollup_refresh = time.monotonic()
                asyncio.create_task(self._refresh_energy_rollups())

            # 5. Low-frequency periodic auto-calibration via Mi Cloud Provider (checked every 5 min)
            if time.monotonic() - self._last_calibration_check >= 300.0:
                self._last_calibration_check = time.monotonic()
                asyncio.create_task(self._run_due_auto_calibrations())

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass

        await self.close_clients()

    async def _refresh_energy_rollups(self) -> None:
        try:
            async with AsyncSessionLocal() as session:
                await refresh_energy_rollups(session, full_rebuild=False)
        except Exception:
            logger.debug("Hourly energy rollup refresh failed", exc_info=True)

    async def _run_due_auto_calibrations(self) -> None:
        from app.db.models import EnergyBaseline
        from app.services.calibration_service import run_micloud_calibration_provider

        try:
            async with AsyncSessionLocal() as session:
                baselines = (
                    await session.scalars(
                        select(EnergyBaseline).where(
                            EnergyBaseline.auto_sync_enabled.is_(True),
                            EnergyBaseline.provider_account_id.is_not(None),
                        )
                    )
                ).all()
                now = datetime.now(timezone.utc)
                for b in baselines:
                    elapsed_min = (now - b.updated_at).total_seconds() / 60.0 if b.updated_at else 9999.0
                    if elapsed_min >= max(15, b.auto_sync_interval_min):
                        logger.info("Running scheduled MiCloud energy auto-calibration (home=%s)", b.home_id)
                        try:
                            await run_micloud_calibration_provider(
                                db=session,
                                provider_account_id=b.provider_account_id,  # type: ignore[arg-type]
                                home_id=b.home_id,
                                tz_name=self.settings.tz,
                                apply=True,
                                apply_device_offsets=True,
                            )
                        except Exception as exc:
                            logger.warning("Scheduled auto-calibration failed: %s", exc)
        except Exception:
            logger.debug("Auto-calibration check error", exc_info=True)

    async def _poll_bucket(
        self,
        account_id: uuid.UUID,
        region: str,
        items: list[ScheduledMetric],
    ) -> list[PropResult]:
        acc = self._accounts.get(account_id)
        if not acc:
            return []

        now_mono = time.monotonic()
        for sm in items:
            sm.next_due = now_mono + sm.interval_sec

        batch_size = max(10, min(150, self.settings.miot_batch_size))
        bkey = (account_id, region)
        collected: list[PropResult] = []

        for i in range(0, len(items), batch_size):
            chunk = items[i : i + batch_size]
            q_items = [
                PropQueryItem(
                    metric_id=sm.metric_id,
                    did=sm.did,
                    siid=sm.siid,
                    piid=sm.piid,
                    scale_factor=sm.scale_factor,
                    value_type=sm.value_type,
                )
                for sm in chunk
            ]
            try:
                self._total_batches += 1
                if acc.auth_type == "demo":
                    res = demo_generator.sample_batch(q_items, now=datetime.now(timezone.utc))
                    collected.extend(res)
                elif acc.auth_type == "oauth2":
                    client = self._oauth_clients.get(account_id)
                    if not client:
                        continue
                    prev_token = client.access_token
                    res = await client.get_properties_batch(region, q_items)
                    collected.extend(res)
                    if client.access_token != prev_token:
                        await self._save_refreshed_oauth(account_id, client)
                elif acc.auth_type == "micloud":
                    client = self._micloud_clients.get(account_id)
                    if not client:
                        continue
                    res = await client.get_properties_batch(region, q_items)
                    collected.extend(res)

                # Reset backoff on success
                self._backoff_sec.pop(bkey, None)
                self._backoff_until.pop(bkey, None)

            except MiRateLimitError as exc:
                self._total_errors += 1
                prev = self._backoff_sec.get(bkey, 5.0)
                nxt = min(300.0, prev * 2.0)
                self._backoff_sec[bkey] = nxt
                self._backoff_until[bkey] = time.monotonic() + nxt
                logger.warning("Rate limited on %s/%s — backing off %.0fs (%s)", account_id, region, nxt, exc)
                break
            except MiAuthExpiredError as exc:
                self._total_errors += 1
                logger.error("Auth expired for account %s: %s", account_id, exc)
                await self._mark_account_status(account_id, "auth_expired", str(exc))
                self._reload_requested.set()
                break
            except Exception as exc:
                self._total_errors += 1
                logger.warning("Poll error on %s/%s: %s", account_id, region, exc)
                self._backoff_until[bkey] = time.monotonic() + 10.0
                break

        return collected

    async def _save_refreshed_oauth(self, account_id: uuid.UUID, client: XiaomiOAuthClient) -> None:
        async with AsyncSessionLocal() as session:
            acc = await session.get(MiAccount, account_id)
            if acc:
                acc.encrypted_credentials = encrypt_credentials(client.credentials)
                acc.oauth_expires_at = client.expires_at_datetime()
                await session.commit()

    async def _mark_account_status(self, account_id: uuid.UUID, status: str, error: str) -> None:
        async with AsyncSessionLocal() as session:
            acc = await session.get(MiAccount, account_id)
            if acc:
                acc.status = status
                acc.last_error = error
                await session.commit()

    async def _emit_heartbeat(self) -> None:
        now_mono = time.monotonic()
        rate_limited = [
            {"account_id": str(aid), "region": reg, "retry_in_sec": round(until - now_mono, 1)}
            for (aid, reg), until in self._backoff_until.items()
            if until > now_mono
        ]
        status_str = "degraded" if rate_limited else ("idle" if not self._metrics else "ok")
        stats = {
            "status": status_str,
            "active_accounts": len(self._accounts),
            "active_metrics": len(self._metrics),
            "global_poll_interval_sec": self._global_poll_interval_sec,
            "last_cycle_ms": self._last_cycle_ms,
            "total_batches": self._total_batches,
            "total_samples": self._total_samples,
            "total_errors": self._total_errors,
            "rate_limited_buckets": rate_limited,
            "mqtt_connected": sum(1 for s in self._mqtt_subscribers if s.connected),
            "mqtt_total": len(self._mqtt_subscribers),
        }
        try:
            async with AsyncSessionLocal() as session:
                await publish_collector_heartbeat(session, stats)
        except Exception:
            logger.debug("Heartbeat publish failed", exc_info=True)
