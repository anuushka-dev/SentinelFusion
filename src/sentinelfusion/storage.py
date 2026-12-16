import hashlib
import secrets
import sqlite3
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Literal
from uuid import UUID

from sentinelfusion.domain import Alert, CommittedEvent, Event, Mode, Snapshot

CredentialScope = Literal["pairing", "operator", "sensor"]
TOKEN_LIFETIMES: dict[CredentialScope, int] = {"pairing": 600, "operator": 28_800, "sensor": 86_400}
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    cursor INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    run_id TEXT NOT NULL,
    observed_at REAL NOT NULL,
    ingested_at REAL NOT NULL,
    alert_scope TEXT,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_lookup ON events(mode, run_id, kind, cursor DESC);
CREATE INDEX IF NOT EXISTS event_retention ON events(ingested_at);
CREATE INDEX IF NOT EXISTS alert_cooldown ON events(alert_scope, ingested_at);
CREATE TABLE IF NOT EXISTS credentials (
    digest TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    expires_at REAL NOT NULL
);
PRAGMA user_version=1;
"""


def wal_version_supported() -> bool:
    version = sqlite3.sqlite_version_info
    return (
        version >= (3, 51, 3) or (3, 50, 7) <= version < (3, 51) or (3, 44, 6) <= version < (3, 45)
    )


class Store:
    def __init__(self, path: Path, retention_days: int, max_events: int) -> None:
        self.lock = RLock()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=3.0)
        self.retention_days = retention_days
        self.max_events = max_events
        self.journal = "delete"
        try:
            self.conn.execute("PRAGMA busy_timeout=3000")
            self.conn.execute("PRAGMA journal_size_limit=8388608")
            # Older system/container SQLite uses rollback journaling pending a supported WAL build.
            journal = "WAL" if wal_version_supported() else "DELETE"
            self.journal = str(self.conn.execute(f"PRAGMA journal_mode={journal}").fetchone()[0])
            version = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise ValueError("This database requires a newer SentinelFusion release")
            if version == 0:
                self.conn.executescript(SCHEMA)
            self.prune()
        except BaseException:
            self.conn.close()
            raise

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def contains(self, event_id: UUID) -> bool:
        with self.lock:
            return (
                self.conn.execute(
                    "SELECT 1 FROM events WHERE event_id=?", (str(event_id),)
                ).fetchone()
                is not None
            )

    def append(self, events: Sequence[Event], cooldown_s: float = 0) -> list[Event]:
        alerts = []
        with self.lock, self.conn:
            for event in events:
                if self._append_event(event, cooldown_s) and isinstance(event.payload, Alert):
                    alerts.append(event)
            self.conn.execute(
                "DELETE FROM events WHERE cursor < COALESCE("
                "(SELECT cursor FROM events ORDER BY cursor DESC LIMIT 1 OFFSET ?), 0)",
                (self.max_events - 1,),
            )
        return alerts

    def prune(self) -> None:
        expired = (datetime.now(UTC) - timedelta(days=self.retention_days)).timestamp()
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM events WHERE ingested_at < ?", (expired,))

    def _append_event(self, event: Event, cooldown_s: float) -> bool:
        scope = None
        run_id = str(event.replay_run_id) if event.replay_run_id else ""
        if isinstance(event.payload, Alert):
            scope = f"{event.mode}:{run_id}:{event.source_id}:{event.payload.category}"
            clock_column = "ingested_at" if event.mode == "live" else "observed_at"
            alert_time = event.ingested_at if event.mode == "live" else event.observed_at
            if (
                cooldown_s
                and self.conn.execute(
                    f"SELECT 1 FROM events WHERE alert_scope=? AND {clock_column}>? LIMIT 1",
                    (scope, alert_time.timestamp() - cooldown_s),
                ).fetchone()
            ):
                return False
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO events "
            "(event_id,kind,mode,run_id,observed_at,ingested_at,alert_scope,body) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                str(event.event_id),
                event.payload.kind,
                event.mode,
                run_id,
                event.observed_at.timestamp(),
                event.ingested_at.timestamp(),
                scope,
                event.model_dump_json(),
            ),
        )
        return cursor.rowcount == 1

    def recent(self, kind: str, mode: Mode, run_id: UUID | None, limit: int = 64) -> list[Event]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT body FROM events WHERE mode=? AND run_id=? AND kind=? "
                "ORDER BY cursor DESC LIMIT ?",
                (mode, str(run_id) if run_id else "", kind, limit),
            ).fetchall()
        return [Event.model_validate_json(body) for (body,) in rows]

    def page(
        self,
        mode: Mode,
        after: int | None,
        limit: int,
        kind: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> Snapshot:
        conditions = ["mode=?"]
        args: list[str | int | float] = [mode]
        if after is not None:
            conditions.append("cursor>?")
            args.append(after)
        if kind:
            conditions.append("kind=?")
            args.append(kind)
        if since:
            conditions.append("observed_at>=?")
            args.append(since.timestamp())
        if until:
            conditions.append("observed_at<=?")
            args.append(until.timestamp())
        ordering = "DESC" if after is None else "ASC"
        with self.lock:
            oldest, latest = self.conn.execute(
                "SELECT COALESCE(MIN(cursor),0),COALESCE(MAX(cursor),0) FROM events"
            ).fetchone()
            rows = self.conn.execute(
                f"SELECT cursor, body FROM events WHERE {' AND '.join(conditions)} "
                f"ORDER BY cursor {ordering} LIMIT ?",
                (*args, limit),
            ).fetchall()
        high_water = rows[-1][0] if after is not None and len(rows) == limit else latest
        return Snapshot(
            events=[
                CommittedEvent(cursor=str(seq), event=Event.model_validate_json(body))
                for seq, body in rows
            ],
            cursor=str(high_water),
            oldest_cursor=str(oldest),
        )

    def issue(self, scope: CredentialScope) -> str:
        with self.lock, self.conn:
            return self._issue(scope)

    def redeem(self, code: str) -> str | None:
        if len(code) > 96:
            return None
        with self.lock, self.conn:
            result = self.conn.execute(
                "DELETE FROM credentials WHERE digest=? AND scope='pairing' AND expires_at>? RETURNING digest",
                (self._token_hash(code), time.time()),
            ).fetchone()
            return self._issue("operator") if result else None

    def allows(self, token: str, scope: CredentialScope) -> bool:
        if not token or len(token) > 96:
            return False
        with self.lock:
            return (
                self.conn.execute(
                    "SELECT 1 FROM credentials WHERE digest=? AND scope=? AND expires_at>?",
                    (self._token_hash(token), scope, time.time()),
                ).fetchone()
                is not None
            )

    def revoke(self, token: str) -> None:
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM credentials WHERE digest=?", (self._token_hash(token),))

    def _issue(self, scope: CredentialScope) -> str:
        self.conn.execute("DELETE FROM credentials WHERE expires_at <= ?", (time.time(),))
        self.conn.execute(
            "DELETE FROM credentials WHERE scope=? AND rowid NOT IN "
            "(SELECT rowid FROM credentials WHERE scope=? ORDER BY expires_at DESC LIMIT 31)",
            (scope, scope),
        )
        token = secrets.token_urlsafe(32)
        self.conn.execute(
            "INSERT INTO credentials VALUES (?,?,?)",
            (self._token_hash(token), scope, time.time() + TOKEN_LIFETIMES[scope]),
        )
        return token

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
