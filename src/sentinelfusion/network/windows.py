"""Passive, explicitly scoped Windows observation through WSL interoperability."""

import asyncio
import ipaddress
import json
import os
import shutil
import struct
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sentinelfusion.domain import InterfaceSample, SensorStatus
from sentinelfusion.network.sensor import (
    Emit,
    FlowAccumulator,
    PacketHeader,
    ip_transport_header,
    transport_header,
)

if TYPE_CHECKING:
    from sentinelfusion.network.traffic import Traffic

PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$adapters = [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()
if ($env:SF_SENSOR_MODE -eq 'list') {
    foreach ($a in $adapters) { [Console]::WriteLine($a.Name) }
    exit
}
$a = $adapters | Where-Object { $_.Name -eq $env:SF_SENSOR_INTERFACE }
if (@($a).Count -ne 1) { exit 2 }
if ($env:SF_SENSOR_MODE -eq 'scope') {
    $ips = @($a.GetIPProperties().UnicastAddresses | ForEach-Object { $_.Address.ToString() })
    [Console]::WriteLine((@{ guid=$a.Id; addresses=$ips; loopback=($a.NetworkInterfaceType -eq 'Loopback') } | ConvertTo-Json -Compress))
    exit
}
$old = $a.GetIPStatistics()
$clock = [Diagnostics.Stopwatch]::StartNew()
while ($null -ne [Console]::ReadLine()) {
    Start-Sleep -Seconds 1
    $new = $a.GetIPStatistics()
    $interval = $clock.Elapsed.TotalSeconds
    $clock.Restart()
    $rx = $new.BytesReceived - $old.BytesReceived
    $tx = $new.BytesSent - $old.BytesSent
    $old = $new
    if ($rx -ge 0 -and $tx -ge 0 -and $interval -gt 0 -and $interval -le 60) {
        [Console]::WriteLine((@{interval_s=$interval;bytes_received=$rx;bytes_sent=$tx} | ConvertTo-Json -Compress))
    } else { [Console]::WriteLine('null') }
}
"""


@asynccontextmanager
async def process(
    *command: str,
    env: dict[str, str] | None = None,
    stdin: int = asyncio.subprocess.DEVNULL,
    stdout: int = asyncio.subprocess.PIPE,
) -> AsyncIterator[asyncio.subprocess.Process]:
    child = await asyncio.create_subprocess_exec(
        *command,
        env=env,
        stdin=stdin,
        stdout=stdout,
        stderr=asyncio.subprocess.DEVNULL,
        limit=32_768,
    )
    try:
        yield child
    finally:
        if child.stdin:
            child.stdin.close()
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
        await child.communicate()


def powershell_env(mode: str, interface: str) -> dict[str, str]:
    env = os.environ.copy()
    env["SF_SENSOR_MODE"] = mode
    env["SF_SENSOR_INTERFACE"] = interface
    env["WSLENV"] = ":".join(
        filter(None, [env.get("WSLENV"), "SF_SENSOR_MODE/w", "SF_SENSOR_INTERFACE/w"])
    )
    return env


def ps_command() -> list[str]:
    executable = (
        shutil.which("powershell.exe")
        or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    return [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", PS]


async def adapter_info(mode: Literal["list", "scope"], interface: str = "") -> str:
    async with process(*ps_command(), env=powershell_env(mode, interface)) as child:
        result, _ = await asyncio.wait_for(child.communicate(), 15)
        if child.returncode:
            raise ValueError("The selected Windows interface is unavailable.")
        return result.decode("utf-8-sig").strip()


async def windows_counters(interface: str, emit: Emit) -> None:
    device: str | None = None
    while True:
        try:
            current_device, _ = await capture_scope(interface)
            if device is None:
                device = current_device
            if current_device != device:
                emit(
                    "windows-sensor",
                    SensorStatus(
                        component="windows",
                        state="unavailable",
                        reason="interface_changed_restart_monitor",
                    ),
                    datetime.now(UTC),
                )
                return
            await _counter_session(interface, emit)
        except OSError, TimeoutError, ValueError:
            pass
        emit(
            "windows-sensor",
            SensorStatus(
                component="windows", state="unavailable", reason="counter_disconnected_retrying"
            ),
            datetime.now(UTC),
        )
        await asyncio.sleep(5)


async def _counter_session(interface: str, emit: Emit) -> None:
    async with process(
        *ps_command(), env=powershell_env("counters", interface), stdin=asyncio.subprocess.PIPE
    ) as child:
        assert child.stdout and child.stdin
        ready = False
        while True:
            child.stdin.write(b"sample\n")
            await child.stdin.drain()
            line = await asyncio.wait_for(child.stdout.readline(), 10)
            if not line:
                break
            data = json.loads(line)
            if data is None:
                emit(
                    "windows-sensor",
                    SensorStatus(
                        component="windows", state="degraded", reason="counter_reset_or_gap"
                    ),
                    datetime.now(UTC),
                )
                ready = False
                continue
            sample = InterfaceSample(interface=interface, **data)
            if not ready:
                emit(
                    "windows-sensor",
                    SensorStatus(component="windows", state="ready", reason="observing_counters"),
                    datetime.now(UTC),
                )
                ready = True
            emit("windows-sensor", sample, datetime.now(UTC))


class CaptureStream:
    """Incrementally decode the bounded classic pcap stream emitted by Dumpcap."""

    def __init__(self, local: set[bytes]) -> None:
        self.local = local
        self.pending = bytearray()
        self.record: struct.Struct | None = None
        self.divisor = 1_000_000
        self.linktype = -1
        self.snaplen = 0

    def feed(self, chunk: bytes) -> Iterator[tuple[float, PacketHeader, int, str, str]]:
        self.pending.extend(chunk)
        offset = 0
        if self.record is None:
            if len(self.pending) < 24:
                return
            formats = {
                bytes.fromhex("d4c3b2a1"): ("<", 1_000_000),
                bytes.fromhex("a1b2c3d4"): (">", 1_000_000),
                bytes.fromhex("4d3cb2a1"): ("<", 1_000_000_000),
                bytes.fromhex("a1b23c4d"): (">", 1_000_000_000),
            }
            magic = bytes(self.pending[:4])
            if magic not in formats:
                raise ValueError("Unsupported capture stream")
            endian, self.divisor = formats[magic]
            major, minor, _, _, self.snaplen, self.linktype = struct.unpack_from(
                endian + "HHIIII", self.pending, 4
            )
            if (
                (major, minor) != (2, 4)
                or not 1 <= self.snaplen <= 96
                or self.linktype not in (0, 1, 108)
            ):
                raise ValueError("Unsupported capture format or link type")
            self.record = struct.Struct(endian + "IIII")
            offset = 24

        while len(self.pending) - offset >= 16:
            sec, frac, length, wire_size = self.record.unpack_from(self.pending, offset)
            if length > self.snaplen or length > wire_size or frac >= self.divisor:
                raise ValueError("Invalid capture record")
            end = offset + 16 + length
            if end > len(self.pending):
                break
            frame = bytes(self.pending[offset + 16 : end])
            offset = end
            src_mac = dst_mac = ""
            if self.linktype == 1:
                packet = transport_header(frame)
                if packet:
                    src_mac, dst_mac = frame[6:12].hex(":"), frame[:6].hex(":")
            elif len(frame) >= 5 and frame[4] >> 4 in (4, 6):
                packet = ip_transport_header(frame, 4, 0x0800 if frame[4] >> 4 == 4 else 0x86DD)
            else:
                continue
            if packet and (packet.source[0] in self.local or packet.destination[0] in self.local):
                yield sec + frac / self.divisor, packet, wire_size, src_mac, dst_mac
        del self.pending[:offset]


async def capture_scope(interface: str) -> tuple[str, frozenset[str]]:
    scope = json.loads(await adapter_info("scope", interface))
    device = r"\Device\NPF_" + (
        "Loopback" if scope["loopback"] else "{" + str(UUID(scope["guid"])).upper() + "}"
    )
    addresses = frozenset(str(ipaddress.ip_address(a.split("%")[0])) for a in scope["addresses"])
    return device, addresses


async def windows_flows(interface: str, emit: Emit, traffic: Traffic | None = None) -> None:
    def status(state: Literal["ready", "unavailable", "degraded"], reason: str) -> None:
        emit(
            "windows-flow",
            SensorStatus(component="flows", state=state, reason=reason),
            datetime.now(UTC),
        )

    capture = Path(shutil.which("dumpcap.exe") or "/mnt/c/Program Files/Wireshark/dumpcap.exe")
    if not capture.is_file():
        status("unavailable", "windows_dumpcap_missing")
        while not capture.is_file():
            await asyncio.sleep(5)
    device: str | None = None
    previous_reason = ""
    while True:
        try:
            current_device, addresses = await capture_scope(interface)
            if device is None:
                device = current_device
            elif current_device != device:
                status("unavailable", "interface_changed_restart_monitor")
                return
            if not addresses:
                if previous_reason != "interface_has_no_addresses":
                    status("unavailable", "interface_has_no_addresses")
                previous_reason = "interface_has_no_addresses"
                await asyncio.sleep(8)
                continue
            async with process(str(capture), "-D") as listing:
                available, _ = await asyncio.wait_for(listing.communicate(), 15)
            if listing.returncode or device.lower().encode() not in available.lower():
                reason = "waiting_for_npcap_adapter"
            else:
                reason = await _capture_packets(
                    interface, device, addresses, capture, emit, traffic, status
                )
                if reason == "interface_changed_restart_monitor":
                    status("unavailable", reason)
                    return
                previous_reason = ""
        except OSError, TimeoutError, ValueError:
            reason = "waiting_for_authorized_adapter"
        if previous_reason != reason:
            status("unavailable", reason)
            previous_reason = reason
        await asyncio.sleep(8)


async def _capture_packets(
    interface: str,
    device: str,
    addresses: frozenset[str],
    capture: Path,
    emit: Emit,
    traffic: Traffic | None,
    status: Callable[[Literal["ready", "degraded", "unavailable"], str], None],
) -> str:
    local = {ipaddress.ip_address(a).packed for a in addresses}
    host_filter = " or ".join("host " + str(a) for a in addresses)
    accumulator = FlowAccumulator()
    decoder = CaptureStream(local)
    ready = False
    # Read directly from Windows. A pipe between two Windows programs mediated by
    # WSL can stall under load. "-" also keeps Dumpcap from opening a capture file.
    async with process(
        str(capture),
        "-i",
        device,
        "-p",
        "-s",
        "96",
        "-f",
        f"({host_filter}) and (tcp or udp)",
        "-F",
        "pcap",
        "-w",
        "-",
    ) as child:
        assert child.stdout
        next_flush = 0.0
        check_scope_at = time.monotonic() + 30
        last_chunk = time.monotonic()
        bytes_at_chunk = 0
        status("degraded", "awaiting_host_headers")
        while True:
            # Dumpcap can deliver a buffered exchange across several pipe reads.
            # Advancing by wall time between those reads can truncate the flow.
            flush_at: float | None = None
            try:
                chunk = await asyncio.wait_for(child.stdout.read(65536), 0.25)
                if not chunk:
                    accumulator.flush("windows-flow", time.time(), emit, interrupted=True)
                    break
                last_chunk = time.monotonic()
                if traffic:
                    bytes_at_chunk = traffic.received + traffic.sent
                for stamp, packet, wire_size, src_mac, dst_mac in decoder.feed(chunk):
                    if not ready:
                        status("ready", "observing_host_headers")
                        ready = True
                    flush_at = stamp
                    accumulator.ingest(packet, stamp, datetime.fromtimestamp(stamp, UTC))
                    if traffic:
                        traffic.packet(
                            stamp,
                            packet.source[0],
                            packet.destination[0],
                            packet.source[1],
                            packet.destination[1],
                            packet.protocol,
                            packet.flags,
                            wire_size,
                            src_mac,
                            dst_mac,
                            packet.source[0] in local,
                        )
            except ValueError:
                return "unsupported_capture_stream"
            except TimeoutError:
                if not decoder.pending:
                    flush_at = time.time()
                # An idle adapter needs no intervention. Retry a blocked provider
                # when Windows reports sustained traffic but the pipe stays silent.
                if (
                    traffic
                    and time.monotonic() - last_chunk >= 30
                    and traffic.received + traffic.sent - bytes_at_chunk >= 65536
                ):
                    return "capture_stalled_retrying"
            if flush_at is not None and time.monotonic() >= next_flush:
                accumulator.flush("windows-flow", flush_at, emit)
                next_flush = time.monotonic() + 0.25
            if time.monotonic() >= check_scope_at:
                current_device, current_addresses = await capture_scope(interface)
                if current_device != device:
                    return "interface_changed_restart_monitor"
                if current_addresses != addresses:
                    return "refreshing_adapter_addresses"
                check_scope_at = time.monotonic() + 30
    return "capture_stopped_retrying"
