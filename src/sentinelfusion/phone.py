import asyncio
import http.client
import json
import re
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sentinelfusion.core.files import write_json


def publish(topic: str, test: bool) -> bool:
    if not re.fullmatch(r"sf-[a-f0-9]{32}", topic):
        return False
    body = (
        b"SentinelFusion test notification."
        if test
        else b"A live security alert is ready in your local SentinelFusion dashboard."
    )
    connection = http.client.HTTPSConnection("ntfy.sh", timeout=5)
    try:
        connection.request(
            "POST",
            "/" + topic,
            body=body,
            headers={"Title": "SentinelFusion", "Content-Type": "text/plain"},
        )
        response = connection.getresponse()
        return 200 <= response.status < 300
    except OSError, http.client.HTTPException:
        return False
    finally:
        connection.close()


class PhoneAlerts:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "phone-alerts.json"
        self.topic = ""
        self.enabled = False
        self.last_attempt = -1e9
        self.last_result = "No notification sent"
        self.last_time: str | None = None
        self.delivery: asyncio.Task[None] | None = None
        try:
            saved = json.loads(self.path.read_bytes())
            if isinstance(saved, dict) and re.fullmatch(
                r"sf-[a-f0-9]{32}", str(saved.get("topic"))
            ):
                self.topic = saved["topic"]
                self.enabled = saved.get("enabled") is True
        except OSError, ValueError:
            pass

    def configure(self, action: str) -> None:
        if action == "prepare":
            topic, enabled = self.topic or "sf-" + secrets.token_hex(16), self.enabled
        elif action == "enable" and self.topic:
            topic, enabled = self.topic, True
        elif action == "disable":
            topic, enabled = "", False
        else:
            raise ValueError("Create a phone topic first")
        write_json(self.path, {"topic": topic, "enabled": enabled})
        self.topic, self.enabled = topic, enabled
        if not topic:
            self.last_result, self.last_time = "No notification sent", None

    def status(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "enabled": self.enabled,
            "result": self.last_result,
            "at": self.last_time,
            "sending": bool(self.delivery and not self.delivery.done()),
        }

    def dispatch(self, *, test: bool = False) -> bool:
        if not self.enabled or not self.topic or (self.delivery and not self.delivery.done()):
            return False
        now = time.monotonic()
        if now - self.last_attempt < (10 if test else 60):
            return False
        self.last_attempt = now
        self.delivery = asyncio.create_task(self._send(self.topic, test))
        return True

    async def _send(self, topic: str, test: bool) -> None:
        ok = await asyncio.to_thread(publish, topic, test)
        if self.topic == topic:
            self.last_result = (
                "Accepted by ntfy" if ok else "Delivery failed; check Internet access and the topic"
            )
            self.last_time = datetime.now(UTC).isoformat()
