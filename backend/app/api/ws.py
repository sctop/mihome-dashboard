from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.deps import verify_ws_token
from app.core.config import get_settings
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ws"])


class LiveBroadcastHub:
    """Manages active authenticated WebSocket clients and pushes 5s live updates."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._clients)
        if not targets:
            return
        text_msg = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await asyncio.wait_for(ws.send_text(text_msg), timeout=3.0)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)


live_hub = LiveBroadcastHub()


@router.websocket("/ws/live")
async def ws_live_stream(ws: WebSocket) -> None:
    settings = get_settings()
    token = ws.cookies.get(settings.cookie_name) or ws.query_params.get("token")
    async with AsyncSessionLocal() as db:
        ok = await verify_ws_token(db, token)
    if not ok:
        await ws.close(code=4401, reason="Unauthorized")
        return

    await live_hub.connect(ws)
    try:
        await ws.send_json({"event": "connected"})
        while True:
            # Keep alive & handle client ping messages
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("WS connection closed unexpectedly", exc_info=True)
    finally:
        await live_hub.disconnect(ws)
