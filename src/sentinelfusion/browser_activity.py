import hmac
import re
import secrets
import time
from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


class PageTransfer(BaseModel):
    """Aggregate Chrome timing entries visible to the explicitly selected top-level tab."""

    model_config = ConfigDict(extra="forbid", strict=True)
    transfer_bytes: int = Field(ge=0, le=2**53 - 1)
    measured: int = Field(ge=0, le=1_000_000)
    resources: int = Field(ge=0, le=1_000_000)

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        if self.measured > self.resources or bool(self.measured) != bool(self.transfer_bytes):
            raise ValueError("Inconsistent page transfer totals")
        return self


class SiteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["active", "dashboard", "idle", "stopped"]
    hostname: str | None = Field(default=None, max_length=253)
    page: PageTransfer | None = None

    @model_validator(mode="after")
    def validate_site(self) -> Self:
        if self.state == "active":
            if not self.hostname or not all(
                LABEL.fullmatch(part) for part in self.hostname.split(".")
            ):
                raise ValueError("Expected a DNS hostname only")
        elif self.hostname is not None or self.page is not None:
            raise ValueError("Only active observations include site data")
        return self


class BrowserActivity:
    """One explicitly paired producer. Site information stays in process memory."""

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self.token = ""
        self.owner = ""
        self.expires = 0.0
        self.seen = 0.0
        self.status = "disabled"
        self.host: str | None = None
        self.at: datetime | None = None
        self.host_seen = 0.0
        self.page: PageTransfer | None = None

    def pair(self, owner: str) -> str:
        self.clear()
        self.token = secrets.token_urlsafe(32)
        self.owner = owner
        self.expires = time.monotonic() + 8 * 3600
        self.status = "awaiting"
        return self.token

    def accepts(self, token: str) -> bool:
        return bool(
            self.token
            and token.isascii()
            and len(token) <= 96
            and time.monotonic() < self.expires
            and hmac.compare_digest(self.token, token)
        )

    def update(self, data: SiteUpdate) -> None:
        if data.state == "stopped":
            self.clear()
            return
        self.status = data.state
        self.seen = time.monotonic()
        if data.state == "active":
            self.host, self.at, self.host_seen = data.hostname, datetime.now(UTC), self.seen
            self.page = data.page
        elif data.state == "idle":
            self.host, self.at, self.page = None, None, None

    def snapshot(self) -> dict[str, str | datetime | PageTransfer | None]:
        now = time.monotonic()
        if now >= self.expires:
            self.clear()
        elif self.seen and now - self.seen >= 90:
            self.status = "stale"
        if now - self.host_seen >= 90 or self.status == "stale":
            self.host, self.at, self.page = None, None, None
        # A closed or suspended tab must not look focused between heartbeats and expiry.
        status = self.status
        if status == "active" and now - self.host_seen > 12:
            status = "dashboard"
        return {
            "status": status,
            "hostname": self.host,
            "observed_at": self.at,
            "page": self.page,
        }
