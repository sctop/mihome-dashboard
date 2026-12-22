from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings

logger = logging.getLogger(__name__)

CHANNEL_CONFIG_CHANGED = "mihome_config_changed"
CHANNEL_METRICS_LIVE = "mihome_metrics_live"
CHANNEL_COLLECTOR_STATUS = "mihome_collector_status"


async def pg_notify(session: AsyncSession, channel: str, payload: dict[str, Any]) -> None:
    """Publish a JSON payload over PostgreSQL NOTIFY (capped safely under 8000 bytes)."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > 7500:
        # Chunk or trim safely if oversized
        raw = json.dumps({"event": payload.get("event", "batch"), "truncated": True})
    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": channel, "payload": raw},
    )


class PgNotifyListener:
    """Resilient asyncpg LISTEN loop that survives database restarts."""

    def __init__(
        self,
        channels: list[str],
        handler: Callable[[str, dict[str, Any]], Awaitable[None]],
    ) -> None:
        self.channels = channels
        self.handler = handler
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run(), name="pg-notify-listener")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        dsn = get_settings().raw_asyncpg_dsn

        while not self._stop_event.is_set():
            conn: asyncpg.Connection | None = None
            try:
                conn = await asyncpg.connect(dsn)
                queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=2000)

                def _callback(_conn: Any, _pid: int, channel: str, payload: str) -> None:
                    try:
                        queue.put_nowait((channel, payload))
                    except asyncio.QueueFull:
                        pass

                for ch in self.channels:
                    await conn.add_listener(ch, _callback)

                logger.info("PgNotifyListener subscribed to %s", ", ".join(self.channels))

                while not self._stop_event.is_set():
                    try:
                        channel, payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        # Periodic heartbeat check on connection
                        await conn.fetchval("SELECT 1")
                        continue

                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        data = {"raw": payload}
                    try:
                        await self.handler(channel, data)
                    except Exception:
                        logger.exception("Error handling PG NOTIFY on channel %s", channel)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("PgNotifyListener disconnected (%s); retrying in 3s...", exc)
                await asyncio.sleep(3.0)
            finally:
                if conn is not None and not conn.is_closed():
                    try:
                        await conn.close()
                    except Exception:
                        pass
