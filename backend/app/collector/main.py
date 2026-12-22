from __future__ import annotations

import asyncio
import logging
import signal
import uuid

from sqlalchemy import func, select

from app.collector.scheduler import CollectorScheduler
from app.core.config import get_settings
from app.core.security import encrypt_credentials
from app.db.models import MiAccount
from app.db.notify import CHANNEL_CONFIG_CHANGED, PgNotifyListener
from app.db.session import AsyncSessionLocal
from app.miot.sync_service import sync_account_inventory

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mihome.collector")


async def _ensure_demo_account_if_enabled() -> None:
    settings = get_settings()
    if not settings.demo_mode:
        return
    async with AsyncSessionLocal() as session:
        count = await session.scalar(select(func.count(MiAccount.id)))
        if count and count > 0:
            return
        logger.info("DEMO_MODE=true and no accounts configured; seeding demo Xiaomi account...")
        demo_acc = MiAccount(
            id=uuid.uuid4(),
            label="演示账号 (CN + SG 模拟)",
            auth_type="demo",
            mi_user_id="demo_888888",
            nickname="MiHome Demo",
            primary_region="cn",
            detected_regions=["cn", "sg"],
            encrypted_credentials=encrypt_credentials({"auth_type": "demo"}),
            mqtt_enabled=False,
            enabled=True,
            status="active",
        )
        session.add(demo_acc)
        await session.flush()
        await sync_account_inventory(session, demo_acc)
        logger.info("Demo account and 24h historical telemetry seeded.")


async def run_collector() -> None:
    await _ensure_demo_account_if_enabled()

    scheduler = CollectorScheduler()

    async def _on_notify(channel: str, payload: dict) -> None:
        if channel == CHANNEL_CONFIG_CHANGED:
            logger.info("Received config change event (%s); hot-reloading collector...", payload.get("event"))
            scheduler.request_reload()

    listener = PgNotifyListener([CHANNEL_CONFIG_CHANGED], _on_notify)
    listener.start()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, scheduler.stop)
        except NotImplementedError:
            # Windows event loops do not support add_signal_handler
            pass

    try:
        await scheduler.run_forever()
    finally:
        await listener.stop()


def main() -> None:
    try:
        asyncio.run(run_collector())
    except KeyboardInterrupt:
        logger.info("Collector stopped by user")


if __name__ == "__main__":
    main()
