"""Bounded, memory-only detail for one explicitly monitored Windows interface."""

import asyncio
import ipaddress
import json
import time
from collections import Counter, defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sentinelfusion.network.windows import powershell_env, process, ps_command

APP_WINDOW_S = 30
OWNER_MAX_AGE_S = 12
type Usage = defaultdict[str | None, Counter[str]]


INVENTORY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$a = [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
    Where-Object { $_.Name -eq $env:SF_SENSOR_INTERFACE } | Select-Object -First 1
if (-not $a) { exit 2 }
$ip = $a.GetIPProperties()
$addresses = @($ip.UnicastAddresses | ForEach-Object { ($_.Address.ToString() -split '%')[0] })
$mac = $a.GetPhysicalAddress().ToString() -replace '(..)(?=.)','$1:'
$neighbors = @{}
$indices = @()
try { $indices += $ip.GetIPv4Properties().Index } catch {}
try { $indices += $ip.GetIPv6Properties().Index } catch {}
foreach ($idx in ($indices | Select-Object -Unique)) {
    try {
        Get-NetNeighbor -InterfaceIndex $idx -ErrorAction Stop | Select-Object -First 256 | ForEach-Object {
            if ($_.State -in 'Reachable','Stale','Delay','Probe','Permanent' -and $_.LinkLayerAddress -match '^([0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}$' -and $_.LinkLayerAddress -ne '00-00-00-00-00-00') {
                $neighbors[($_.IPAddress -split '%')[0]] = $_.LinkLayerAddress.Replace('-',':')
            }
        }
    } catch {}
}
$apps = @{}
$method = 'Windows TCP table'
$sampled = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
try {
    $rows = @(Get-NetTCPConnection -State Established -ErrorAction Stop | Where-Object {
        ($_.LocalAddress -split '%')[0] -in $addresses
    } | Select-Object -First 128 | ForEach-Object {
        $procId = [int]$_.OwningProcess
        if (!$apps.ContainsKey($procId)) { $apps[$procId] = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName }
        $peer = ($_.RemoteAddress -split '%')[0]
        @{local_ip=$_.LocalAddress;local_port=[int]$_.LocalPort;remote_ip=$peer;remote_port=[int]$_.RemotePort;
          process=$apps[$procId];peer_mac=$neighbors[$peer]}
    })
} catch {
    $method = 'Windows TCP table (process names unavailable)'
    $rows = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpConnections() |
        Where-Object { $_.State -eq 'Established' -and ($_.LocalEndPoint.Address.ToString() -split '%')[0] -in $addresses } |
        Select-Object -First 128 | ForEach-Object {
          $peer = ($_.RemoteEndPoint.Address.ToString() -split '%')[0]
          @{local_ip=$_.LocalEndPoint.Address.ToString();local_port=$_.LocalEndPoint.Port;
            remote_ip=$peer;remote_port=$_.RemoteEndPoint.Port;process=$null;peer_mac=$neighbors[$peer]}
        })
}
$udp = @()
$udpAvailable = $false
try {
    $bindings = @(Get-NetUDPEndpoint -ErrorAction Stop | Where-Object {
        $local = ($_.LocalAddress -split '%')[0]
        $local -in $addresses -or $local -in @('0.0.0.0','::')
    } | Select-Object -First 513)
    # A truncated table could hide another owner of the same UDP port.
    if ($bindings.Count -le 512) {
        $udp = @($bindings | ForEach-Object {
            $procId = [int]$_.OwningProcess
            if (!$apps.ContainsKey($procId)) {
                $apps[$procId] = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName
            }
            @{local_ip=$_.LocalAddress;local_port=[int]$_.LocalPort;process=$apps[$procId]}
        })
        $udpAvailable = $true
    }
} catch { $udp = @() }
[Console]::WriteLine((@{device=[Environment]::MachineName;mac=$mac;addresses=$addresses;
    connections=$rows;method=$method;udp=$udp;udp_available=$udpAvailable;sampled_ms=$sampled} |
    ConvertTo-Json -Depth 4 -Compress))
"""


def review_reason(port: int) -> str | None:
    return {
        23: "Remote port 23 is commonly used for unencrypted Telnet. Check whether this connection is expected.",
        21: "Remote port 21 is commonly used for FTP control. Verify that secure transfer was intended.",
    }.get(port)


class Traffic:
    def __init__(self) -> None:
        self.packets: deque[dict[str, Any]] = deque(maxlen=256)
        self.received = 0
        self.sent = 0
        self.inventory: dict[str, Any] | None = None
        self.inventory_at = 0.0
        self.error: str | None = None
        self.sequence = 0
        self._tcp: dict[tuple[bytes, int, bytes, int], str | None] = {}
        self._udp: dict[tuple[bytes, int], str | None] = {}
        self._sampled = 0.0
        self._usage: dict[int, Usage] = {}
        self._attribution = "Unavailable"
        self.watched_apps: set[str] = set()
        self.present_watched: set[str] = set()

    def _index_owners(self, info: dict[str, Any]) -> None:
        """Resolve wildcard binds only against the selected adapter's address family."""
        addresses = {ipaddress.ip_address(a).packed for a in info["addresses"]}
        self._tcp.clear()
        self._udp.clear()
        for row in info["connections"]:
            local = ipaddress.ip_address(row["local_ip"]).packed
            peer = ipaddress.ip_address(row["remote_ip"]).packed
            key = (local, row["local_port"], peer, row["remote_port"])
            if local in addresses:
                self._tcp[key] = None if key in self._tcp else row["process"] or None
        for row in info.pop("udp"):
            bind = ipaddress.ip_address(row["local_ip"])
            for address in addresses:
                if bind.packed == address or (
                    bind.is_unspecified and len(bind.packed) == len(address)
                ):
                    udp_key = (address, row["local_port"])
                    self._udp[udp_key] = None if udp_key in self._udp else row["process"] or None
        self._sampled = info.pop("sampled_ms") / 1000
        udp_available = info.pop("udp_available")
        has_tcp = info["method"] == "Windows TCP table"
        self._attribution = (
            "TCP + UDP"
            if has_tcp and udp_available
            else ("TCP only" if has_tcp else "UDP only" if udp_available else "Unavailable")
        )

    def _record_usage(self, stamp: float, owner: str | None, size: int, outbound: bool) -> None:
        # Count every frame in fixed one-second buckets, independent of the short packet view.
        second = int(stamp)
        now = int(time.time())
        if second <= now - APP_WINDOW_S or second > now:
            return
        if second not in self._usage:
            self._usage = {
                s: bucket for s, bucket in self._usage.items() if now - APP_WINDOW_S < s <= now
            }
            self._usage[second] = defaultdict(Counter)
        stats = self._usage[second][owner]
        stats["tx" if outbound else "rx"] += size
        stats["packets"] += 1

    def _usage_rows(self, now: int) -> list[dict[str, Any]]:
        totals: Usage = defaultdict(Counter)
        for second, bucket in list(self._usage.items()):
            if second <= now - APP_WINDOW_S or second > now:
                del self._usage[second]
                continue
            for owner, usage in bucket.items():
                totals[owner].update(usage)
        rows = [
            {"process": owner, "rx": usage["rx"], "tx": usage["tx"], "packets": usage["packets"]}
            for owner, usage in totals.items()
        ]
        return sorted(rows, key=lambda row: row["rx"] + row["tx"], reverse=True)

    def watch_app(self, name: str, watching: bool) -> None:
        key = name.casefold()
        if not watching:
            self.watched_apps.discard(key)
            self.present_watched.discard(key)
            return
        known = self.snapshot()["host"]
        if not known or not any(
            (row["process"] or "").casefold() == key for row in known["connections"]
        ):
            raise ValueError("Choose an app from the current connection table")
        if len(self.watched_apps) >= 16 and key not in self.watched_apps:
            raise ValueError("Remove a watched app before adding another")
        self.watched_apps.add(key)

    async def observe_host(
        self,
        interface: str,
        on_review: Callable[[int], None],
        on_watched: Callable[[], None] | None = None,
    ) -> None:
        previous: set[int] = set()
        while True:
            try:
                async with process(
                    *ps_command()[:-1], INVENTORY, env=powershell_env("inventory", interface)
                ) as child:
                    raw, _ = await asyncio.wait_for(child.communicate(), 20)
                    if child.returncode or len(raw) > 256_000:
                        raise ValueError("host inspection failed")
                info = json.loads(raw)
                self._index_owners(info)
                reviewed = set()
                present = set()
                for row in info["connections"]:
                    row["review"] = review_reason(row["remote_port"])
                    if row["review"]:
                        reviewed.add(row["remote_port"])
                    app = (row["process"] or "").casefold()
                    if app in self.watched_apps:
                        present.add(app)
                if present - self.present_watched and on_watched:
                    on_watched()
                self.present_watched = present
                for port in sorted(reviewed - previous):
                    on_review(port)
                previous = reviewed
                self.inventory = {**info, "observed_at": datetime.now(UTC).isoformat()}
                self.inventory_at = time.monotonic()
                self.error = None
            except OSError, ValueError, TimeoutError, KeyError:
                self.inventory = None
                self._tcp.clear()
                self._udp.clear()
                self.error = "Windows could not read the adapter or TCP table."
            await asyncio.sleep(4)

    def packet(
        self,
        stamp: float,
        src: bytes,
        dst: bytes,
        sport: int,
        dport: int,
        protocol: int,
        flags: int,
        size: int,
        src_mac: str,
        dst_mac: str,
        outbound: bool,
    ) -> None:
        owner = None
        if 0 <= stamp - self._sampled <= OWNER_MAX_AGE_S:
            local, local_port, peer, peer_port = (
                (src, sport, dst, dport) if outbound else (dst, dport, src, sport)
            )
            if protocol == 6:
                owner = self._tcp.get((local, local_port, peer, peer_port))
            elif protocol == 17:
                owner = self._udp.get((local, local_port))
        self._record_usage(stamp, owner, size, outbound)
        self.sequence += 1
        self.packets.appendleft(
            {
                "id": self.sequence,
                "process": owner,
                "time": stamp,
                "src": str(ipaddress.ip_address(src)),
                "dst": str(ipaddress.ip_address(dst)),
                "sport": sport,
                "dport": dport,
                "protocol": "TCP" if protocol == 6 else "UDP",
                "flags": flags,
                "bytes": size,
                "src_mac": src_mac,
                "dst_mac": dst_mac,
                "outbound": outbound,
            }
        )

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        cutoff = now - 60
        while self.packets and self.packets[-1]["time"] < cutoff:
            self.packets.pop()
        return {
            "host": self.inventory if time.monotonic() - self.inventory_at < 25 else None,
            "error": self.error,
            "rx": self.received,
            "tx": self.sent,
            "packets": [p for p in self.packets if p["time"] >= cutoff],
            "seen_packets": self.sequence,
            "app_window_s": APP_WINDOW_S,
            "app_usage": self._usage_rows(int(now)),
            "attribution": self._attribution
            if self.inventory and 0 <= now - self._sampled <= OWNER_MAX_AGE_S
            else "Unavailable",
            "watched_apps": sorted(self.watched_apps),
        }
