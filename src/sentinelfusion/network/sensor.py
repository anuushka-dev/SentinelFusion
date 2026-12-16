import asyncio
import ipaddress
import socket
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import psutil

from sentinelfusion.domain import FlowObservation, InterfaceSample, SensorStatus
from sentinelfusion.network.features import FEATURE_MAXIMA, FlowFeatures

Observation = InterfaceSample | FlowObservation | SensorStatus
Emit = Callable[[str, Observation, datetime], bool]
Endpoint = tuple[bytes, int]
FlowKey = tuple[Endpoint, Endpoint, int]
MAX_ACTIVE_S = 120


@dataclass
class PacketHeader:
    source: Endpoint
    destination: Endpoint
    protocol: int
    flags: int


def transport_header(buffer: bytes) -> PacketHeader | None:
    """Read Ethernet and transport headers. Payload contents are never used."""
    if len(buffer) < 14:
        return None
    offset = 14
    ether_type = int.from_bytes(buffer[12:14])
    if ether_type in (0x8100, 0x88A8) and len(buffer) >= 18:
        ether_type, offset = int.from_bytes(buffer[16:18]), 18
    return ip_transport_header(buffer, offset, ether_type)


def ip_transport_header(buffer: bytes, offset: int, ether_type: int) -> PacketHeader | None:
    if ether_type == 0x0800 and len(buffer) >= offset + 20:
        ip_size = (buffer[offset] & 15) * 4
        if ip_size < 20 or int.from_bytes(buffer[offset + 6 : offset + 8]) & 0x3FFF:
            return None
        protocol = buffer[offset + 9]
        source, target = buffer[offset + 12 : offset + 16], buffer[offset + 16 : offset + 20]
    elif ether_type == 0x86DD and len(buffer) >= offset + 40:
        ip_size = 40
        protocol = buffer[offset + 6]
        source, target = buffer[offset + 8 : offset + 24], buffer[offset + 24 : offset + 40]
    else:
        return None
    transport = offset + ip_size
    if protocol not in (6, 17) or len(buffer) < transport + (14 if protocol == 6 else 4):
        return None
    source_port, target_port = struct.unpack_from("!HH", buffer, transport)
    flags = buffer[transport + 13] if protocol == 6 else 0
    return PacketHeader((source, source_port), (target, target_port), protocol, flags)


@dataclass
class Flow:
    first: float
    last: float
    observed_at: datetime
    destination_port: int
    protocol: int
    forward: int = 1
    backward: int = 0
    fin_forward: bool = False
    fin_backward: bool = False

    def quiet(self, stamp: float, idle_s: float) -> bool:
        # Allow time for a final TCP acknowledgement after the two FINs.
        return stamp - self.last >= (0.25 if self.fin_forward and self.fin_backward else idle_s)

    def observation(self) -> FlowObservation:
        return FlowObservation(
            protocol="TCP" if self.protocol == 6 else "UDP",
            features=FlowFeatures(
                duration_us=round((self.last - self.first) * 1_000_000),
                packets_forward=self.forward,
                packets_backward=self.backward,
                destination_port=self.destination_port,
            ),
        )


class FlowAccumulator:
    def __init__(self, maximum: int = 512, idle_s: float = 5.0) -> None:
        self.maximum = maximum
        self.idle_s = idle_s
        self.flows: dict[FlowKey, Flow] = {}
        self._completed: list[Flow] = []
        self.dropped = 0
        self.reported_drops = 0
        self.last_drop_at: float | None = None

    def _complete(self, key: FlowKey) -> None:
        # Several connections can close in one capture chunk before the next flush.
        flow = self.flows.pop(key)
        if len(self._completed) < self.maximum:
            self._completed.append(flow)
        else:
            self.dropped += 1

    def ingest(self, packet: PacketHeader, stamp: float, observed: datetime) -> None:
        forward = (packet.source, packet.destination, packet.protocol)
        reverse = (packet.destination, packet.source, packet.protocol)
        key = reverse if reverse in self.flows else forward
        flow = self.flows.get(key)
        # An opening SYN excludes ACK, FIN and RST. Retransmissions still count.
        opening = packet.protocol == 6 and packet.flags & 0x17 == 0x02
        if flow is not None:
            if stamp < flow.first:
                # Capture order no longer establishes the initiator or duration.
                del self.flows[key]
                self.dropped += 1
                return
            if flow.quiet(stamp, self.idle_s) or (
                opening and flow.fin_forward and flow.fin_backward
            ):
                self._complete(key)
                flow = None
        if flow is None:
            if packet.protocol == 6 and not opening:
                return
            if len(self.flows) >= self.maximum:
                self.dropped += 1
                return
            self.flows[forward] = Flow(
                stamp, stamp, observed, packet.destination[1], packet.protocol
            )
            return

        if key == forward:
            flow.forward += 1
            flow.fin_forward |= bool(packet.flags & 1)
        else:
            flow.backward += 1
            flow.fin_backward |= bool(packet.flags & 1)
        # Small reorderings inside the observed interval must not shorten the flow.
        if stamp >= flow.last:
            flow.last, flow.observed_at = stamp, observed
        if (
            flow.last - flow.first > MAX_ACTIVE_S
            or flow.forward > FEATURE_MAXIMA[1]
            or flow.backward > FEATURE_MAXIMA[2]
        ):
            del self.flows[key]
            self.dropped += 1
        elif packet.protocol == 6 and packet.flags & 0x04:
            self._complete(key)

    def drain(self, stamp: float) -> list[Flow]:
        rows, self._completed = self._completed, []
        for key, flow in list(self.flows.items()):
            if flow.quiet(stamp, self.idle_s):
                del self.flows[key]
                rows.append(flow)
            elif stamp - flow.first >= MAX_ACTIVE_S:
                del self.flows[key]
                self.dropped += 1
        return rows

    def flush(self, source: str, stamp: float, emit: Emit, *, interrupted: bool = False) -> None:
        """Publish completed flows and recover health after a clean, productive interval."""
        rows = self.drain(stamp)
        if interrupted:
            self.dropped += len(self.flows)
            self.flows.clear()
        for flow in rows:
            if not emit(source, flow.observation(), flow.observed_at):
                self.dropped += 1
        if self.dropped > self.reported_drops:
            self.last_drop_at = stamp
            status = SensorStatus(
                component="flows",
                state="degraded",
                reason="observation_dropped",
                dropped=self.dropped,
            )
            if emit(source, status, datetime.now(UTC)):
                self.reported_drops = self.dropped
        elif rows and self.last_drop_at is not None and stamp - self.last_drop_at >= 10:
            status = SensorStatus(
                component="flows", state="ready", reason="observing_headers", dropped=self.dropped
            )
            if emit(source, status, datetime.now(UTC)):
                self.last_drop_at = None


async def interface_counters(interface: str, emit: Emit) -> None:
    previous = None
    previous_at = time.monotonic()
    state = ""
    while True:
        counters = psutil.net_io_counters(pernic=True, nowrap=False).get(interface)
        now = time.monotonic()
        wall = datetime.now(UTC)
        if counters is None:
            if state != "missing":
                emit(
                    "wsl-counter",
                    SensorStatus(
                        component="network", state="unavailable", reason="interface_missing"
                    ),
                    wall,
                )
            state, previous = "missing", None
        else:
            if state != "ready":
                emit(
                    "wsl-counter",
                    SensorStatus(component="network", state="ready", reason="observing_counters"),
                    wall,
                )
            state = "ready"
            if previous is not None:
                delta = tuple(
                    current - before
                    for current, before in zip(counters[:4], previous[:4], strict=True)
                )
                elapsed = now - previous_at
                if min(delta) >= 0 and 0 < elapsed <= 60:
                    emit(
                        "wsl-counter",
                        InterfaceSample(
                            interface=interface,
                            interval_s=elapsed,
                            bytes_sent=delta[0],
                            bytes_received=delta[1],
                            packets_sent=delta[2],
                            packets_received=delta[3],
                        ),
                        wall,
                    )
                else:
                    emit(
                        "wsl-counter",
                        SensorStatus(
                            component="network", state="degraded", reason="counter_reset_or_gap"
                        ),
                        wall,
                    )
                    state = "reset"
            previous = counters
        previous_at = now
        await asyncio.sleep(1)


async def passive_flows(interface: str, emit: Emit) -> None:
    wall = datetime.now(UTC)
    if not hasattr(socket, "AF_PACKET"):
        emit(
            "wsl-flow",
            SensorStatus(component="flows", state="unavailable", reason="platform_unsupported"),
            wall,
        )
        return
    capture = None
    try:
        capture = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
        capture.bind((interface, 0))
        capture.setblocking(False)
    except OSError:
        if capture:
            capture.close()
        emit(
            "wsl-flow",
            SensorStatus(
                component="flows", state="unavailable", reason="capture_permission_or_interface"
            ),
            wall,
        )
        return

    emit(
        "wsl-flow", SensorStatus(component="flows", state="ready", reason="observing_headers"), wall
    )
    flow_table = FlowAccumulator()
    loop = asyncio.get_running_loop()
    next_flush = loop.time()
    next_address_refresh = loop.time()
    local_addresses: set[bytes] = set()
    try:
        while True:
            if loop.time() >= next_address_refresh:
                local_addresses = {
                    ipaddress.ip_address(item.address.split("%")[0]).packed
                    for item in psutil.net_if_addrs().get(interface, [])
                    if item.family in (socket.AF_INET, socket.AF_INET6)
                }
                next_address_refresh = loop.time() + 5
            try:
                data, address = await asyncio.wait_for(loop.sock_recvfrom(capture, 96), 0.4)
            except TimeoutError:
                data, address = b"", ()
            if data and not (interface == "lo" and len(address) > 2 and address[2] == 4):
                packet = transport_header(data)
                if packet and (
                    packet.source[0] in local_addresses or packet.destination[0] in local_addresses
                ):
                    flow_table.ingest(packet, loop.time(), datetime.now(UTC))
            if loop.time() >= next_flush:
                flow_table.flush("wsl-flow", loop.time(), emit)
                next_flush = loop.time() + 0.25
    except OSError:
        emit(
            "wsl-flow",
            SensorStatus(component="flows", state="unavailable", reason="capture_stopped"),
            datetime.now(UTC),
        )
    finally:
        capture.close()
