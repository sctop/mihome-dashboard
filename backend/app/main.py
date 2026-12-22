from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import accounts, auth, dashboards, devices, exports, groups, metrics, system, tariffs, ws
from app.core.config import get_settings
from app.db.notify import CHANNEL_COLLECTOR_STATUS, CHANNEL_METRICS_LIVE, PgNotifyListener

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mihome.web")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async def _on_pg_notify(channel: str, payload: dict[str, Any]) -> None:
        if channel == CHANNEL_METRICS_LIVE:
            await ws.live_hub.broadcast({"channel": "metrics", **payload})
        elif channel == CHANNEL_COLLECTOR_STATUS:
            await ws.live_hub.broadcast({"channel": "collector", **payload})

    listener = PgNotifyListener([CHANNEL_METRICS_LIVE, CHANNEL_COLLECTOR_STATUS], _on_pg_notify)
    listener.start()
    yield
    await listener.stop()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(accounts.router, prefix=API_PREFIX)
app.include_router(devices.router, prefix=API_PREFIX)
app.include_router(groups.router, prefix=API_PREFIX)
app.include_router(metrics.router, prefix=API_PREFIX)
app.include_router(tariffs.router, prefix=API_PREFIX)
app.include_router(dashboards.router, prefix=API_PREFIX)
app.include_router(exports.router, prefix=API_PREFIX)
app.include_router(system.router, prefix=API_PREFIX)
app.include_router(ws.router, prefix=API_PREFIX)


@app.get(f"{API_PREFIX}/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# Serve built Vue 3 SPA when static directory exists (Docker / production)
static_path = Path(settings.static_dir)
if static_path.exists() and (static_path / "index.html").exists():
    assets_dir = static_path / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        candidate = static_path / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(static_path / "index.html"))
