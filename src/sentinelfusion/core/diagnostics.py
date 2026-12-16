import platform
import sqlite3
import sys
from typing import TypedDict

from sentinelfusion.core.config import Settings


class Diagnostics(TypedDict):
    python: str
    python_supported: bool
    platform: str
    wsl: bool
    sqlite: str
    sqlite_wal_version_supported: bool
    environment: str
    profile: str
    bind: str
    deferred_features: str


def collect_diagnostics(settings: Settings) -> Diagnostics:
    sqlite_version = sqlite3.sqlite_version_info
    # The two older versions identify fixed maintenance branches with an upstream backport.
    wal_version_supported = (
        sqlite_version >= (3, 51, 3)
        or ((3, 50, 7) <= sqlite_version < (3, 51))
        or ((3, 44, 6) <= sqlite_version < (3, 45))
    )
    return {
        "python": platform.python_version(),
        "python_supported": (3, 14) <= sys.version_info[:2] < (3, 16),
        "platform": f"{platform.system()} {platform.machine()}",
        "wsl": platform.system() == "Linux" and "microsoft" in platform.release().lower(),
        "sqlite": sqlite3.sqlite_version,
        "sqlite_wal_version_supported": wal_version_supported,
        "environment": settings.app_env,
        "profile": settings.app_profile,
        "bind": f"{settings.app_host}:{settings.app_port}",
        "deferred_features": "disabled",
    }
