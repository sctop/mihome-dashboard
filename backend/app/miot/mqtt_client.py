from __future__ import annotations

import asyncio
import json
import logging
import ssl
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt

from app.miot.oauth_client import mqtt_broker_host

logger = logging.getLogger(__name__)


class XiaomiCloudMqttSubscriber:
    """Subscribes to Xiaomi Home Official OAuth2 Cloud MQTT broker for real-time property push."""

    def __init__(
        self,
        account_id: str,
        region: str,
        oauth_client_id: str,
        access_token: str,
        device_id: str,
        dids: list[str],
        loop: asyncio.AbstractEventLoop,
        on_property_event: Callable[[str, int, int, Any, datetime], None],
    ) -> None:
        self.account_id = account_id
        self.region = region
        self.oauth_client_id = oauth_client_id
        self.access_token = access_token
        self.device_id = device_id
        self.dids = list(set(dids))
        self.loop = loop
        self.on_property_event = on_property_event
        self.connected = False
        self.last_error: str | None = None
        self._client: mqtt.Client | None = None

    def start(self) -> None:
        if not self.dids or not self.access_token or not self.oauth_client_id:
            return
        client_id = (
            self.device_id
            if self.device_id.startswith("ha.")
            else f"ha.{self.device_id}"
        )
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv5,
        )
        client.username_pw_set(username=self.oauth_client_id, password=self.access_token)
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        client.reconnect_delay_set(min_delay=5, max_delay=120)

        def _on_connect(c: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
            if reason_code == 0 or str(reason_code) == "Success":
                self.connected = True
                self.last_error = None
                logger.info(
                    "MQTT connected for account=%s region=%s (%d devices)",
                    self.account_id,
                    self.region,
                    len(self.dids),
                )
                for did in self.dids:
                    c.subscribe(f"device/{did}/up/properties_changed", qos=0)
            else:
                self.connected = False
                self.last_error = f"MQTT connect rejected: {reason_code}"
                logger.warning(self.last_error)

        def _on_disconnect(_c: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
            self.connected = False
            logger.debug("MQTT disconnected for %s/%s: %s", self.account_id, self.region, reason_code)

        def _on_message(_c: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                payload = json.loads(msg.payload.decode("utf-8"))
                now = datetime.now(timezone.utc)
                params = payload.get("params")
                items = params if isinstance(params, list) else ([params] if isinstance(params, dict) else [])
                for item in items:
                    did = str(item.get("did") or "")
                    siid = int(item.get("siid", 0))
                    piid = int(item.get("piid", 0))
                    if did and siid > 0 and piid > 0 and "value" in item:
                        self.loop.call_soon_threadsafe(
                            self.on_property_event,
                            did,
                            siid,
                            piid,
                            item["value"],
                            now,
                        )
            except Exception as exc:
                logger.debug("Failed parsing MQTT message on %s: %s", msg.topic, exc)

        client.on_connect = _on_connect
        client.on_disconnect = _on_disconnect
        client.on_message = _on_message
        self._client = client

        host = mqtt_broker_host(self.region)
        try:
            client.connect_async(host, port=8883, keepalive=60)
            client.loop_start()
        except Exception as exc:
            self.last_error = str(exc)
            logger.warning("MQTT start failed for %s (%s): %s", host, self.account_id, exc)

    def stop(self) -> None:
        if self._client:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self.connected = False
