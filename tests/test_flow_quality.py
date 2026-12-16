"""Synthetic, in-memory checks of the four measured live model inputs."""

import asyncio
import struct
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from sentinelfusion.domain import FlowObservation, SensorStatus
from sentinelfusion.network import windows
from sentinelfusion.network.sensor import FlowAccumulator, PacketHeader

CLIENT = (bytes([192, 0, 2, 7]), 51000)
PEER = (bytes([198, 51, 100, 7]), 443)


def observe(table, stamp, flags=0, *, reply=False, protocol=6):
    source, target = (PEER, CLIENT) if reply else (CLIENT, PEER)
    table.ingest(
        PacketHeader(source, target, protocol, flags), stamp, datetime.fromtimestamp(stamp, UTC)
    )


def vectors(table, stamp):
    return [flow.observation().features.vector() for flow in table.drain(stamp)]


def test_udp_reuse_at_idle_boundary_separates_flows_before_next_flush():
    table = FlowAccumulator()
    observe(table, 10, protocol=17)
    observe(table, 10.125, reply=True, protocol=17)
    observe(table, 15.125, reply=True, protocol=17)
    observe(table, 15.250, protocol=17)
    assert vectors(table, 15.5) == [(125000, 1, 1, 443)]
    assert vectors(table, 21) == [(125000, 1, 1, 51000)]
    assert vectors(table, 22) == []


def test_tcp_reset_includes_closing_direction_without_merging_next_handshake():
    table = FlowAccumulator()
    observe(table, 10, 0x02)
    observe(table, 10.125, 0x02)  # retransmitted opening SYN
    observe(table, 10.250, 0x12, reply=True)
    observe(table, 10.375, 0x10)
    observe(table, 10.500, 0x14, reply=True)
    observe(table, 10.625, 0x10)  # late ACK cannot start a connection
    observe(table, 10.750, 0x02)
    observe(table, 10.875, 0x12, reply=True)
    observe(table, 11, 0x04)
    assert vectors(table, 11) == [(500000, 3, 2, 443), (250000, 2, 1, 443)]
    assert not table.flows
    assert vectors(table, 17) == []


def test_tcp_fin_pair_counts_final_ack_and_separates_immediate_reuse():
    table = FlowAccumulator()
    observe(table, 10, 0x02)
    observe(table, 10.125, 0x12, reply=True)
    observe(table, 10.250, 0x10)
    observe(table, 10.375, 0x11, reply=True)
    observe(table, 10.500, 0x11)
    observe(table, 10.625, 0x10, reply=True)
    observe(table, 10.750, 0x02, reply=True)
    observe(table, 10.875, 0x12)
    assert vectors(table, 11) == [(625000, 3, 3, 443)]
    assert vectors(table, 16) == [(125000, 1, 1, 51000)]


def test_idle_tcp_segment_cannot_reopen_or_extend_a_previous_observation():
    table = FlowAccumulator()
    observe(table, 10, 0x02)
    observe(table, 10.125, 0x12, reply=True)
    for flag in (0x10, 0x12, 0x04, 0x03, 0x06):
        observe(table, 15.125, flag)
    assert vectors(table, 15.125) == [(125000, 1, 1, 443)]
    assert not table.flows


def test_reordered_packet_preserves_last_observation_and_duration():
    table = FlowAccumulator()
    observe(table, 10, 0x02)
    observe(table, 10.375, 0x10)
    observe(table, 10.125, 0x12, reply=True)
    rows = table.drain(16)
    assert len(rows) == 1
    assert rows[0].observation().features.vector() == (375000, 2, 1, 443)
    assert rows[0].observed_at == datetime.fromtimestamp(10.375, UTC)


def test_backward_clock_jump_drops_only_the_invalid_flow():
    table = FlowAccumulator()
    observe(table, 10, 0x02)
    observe(table, 10, protocol=17)
    observe(table, 9, 0x12, reply=True)
    events = []
    table.flush("windows-flow", 16, lambda src, row, at: events.append(row) is None)
    assert len(events) == 2
    assert isinstance(events[0], FlowObservation)
    assert events[0].protocol == "UDP"
    assert isinstance(events[1], SensorStatus)
    assert events[1].state == "degraded" and events[1].dropped == 1


def test_bounded_completed_buffer_and_active_age_limit_are_accounted_for():
    table = FlowAccumulator(maximum=1)
    for n in range(4):
        observe(table, 10 + n, 0x02)
        observe(table, 10.125 + n, 0x14, reply=True)
    assert vectors(table, 15) == [(125000, 1, 1, 443)]
    assert table.dropped == 3
    for n in range(122):
        observe(table, 16 + n, protocol=17)
    assert vectors(table, 150) == []
    assert table.dropped == 4


def record(stamp, micros, flags, reply=False):
    (src, sport), (dst, dport) = (PEER, CLIENT) if reply else (CLIENT, PEER)
    ethernet = bytes(12) + bytes.fromhex("0800")
    ip = bytes.fromhex("450000280000000040060000") + src + dst
    tcp = struct.pack("!HH", sport, dport) + bytes(8) + bytes([0x50, flags]) + bytes(6)
    frame = ethernet + ip + tcp
    return struct.pack("<IIII", stamp, micros, len(frame), len(frame)) + frame


@pytest.mark.parametrize("delay", [0, 6])
def test_windows_buffered_flow_crosses_pipe_reads_without_using_delivery_time(monkeypatch, delay):
    now = 1_800_000_000
    stamp = now - delay
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 96, 1)
    chunks = iter([header + record(stamp, 0, 0x02), record(stamp, 125000, 0x12, True), b""])
    events = []

    async def read(size):
        return next(chunks)

    @asynccontextmanager
    async def provider(*args, **kwargs):
        yield SimpleNamespace(stdout=SimpleNamespace(read=read))

    monkeypatch.setattr(windows, "process", provider)
    monkeypatch.setattr(windows.time, "time", lambda: now + 0.25)
    outcome = asyncio.run(
        windows._capture_packets(
            "test",
            "test",
            frozenset({"192.0.2.7"}),
            Path("unused"),
            lambda source, row, at: events.append((row, at)) is None,
            None,
            lambda *_: None,
        )
    )
    assert outcome == "capture_stopped_retrying"
    assert len(events) == 1
    row, at = events[0]
    if delay:
        assert isinstance(row, FlowObservation)
        assert row.features.vector() == (125000, 1, 1, 443)
        assert at == datetime.fromtimestamp(stamp + 0.125, UTC)
    else:
        assert isinstance(row, SensorStatus)
        assert row.state == "degraded" and row.dropped == 1
