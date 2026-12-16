import json
import struct
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from sentinelfusion.api.app import create_app
from sentinelfusion.core.config import load_settings
from sentinelfusion.core.files import digest
from sentinelfusion.domain import Event, FlowObservation, InterfaceSample, PersonCount, Prediction
from sentinelfusion.fusion import FusionPolicy, correlate, derive_network
from sentinelfusion.ml.quality import evaluation_counts
from sentinelfusion.ml.registry import load_model, publish
from sentinelfusion.network.features import FlowFeatures
from sentinelfusion.network.sensor import FlowAccumulator, PacketHeader, transport_header
from sentinelfusion.runtime import Runtime, data_store
from sentinelfusion.vision import load_rgb

ORIGIN = {"Origin": "http://localhost"}
MODEL = "a" * 64
CLOCK = datetime(2026, 1, 1, tzinfo=UTC)


def event(payload, *, when=CLOCK, mode="live", run=None):
    return Event(
        payload=payload,
        event_id=uuid4(),
        source_id="fixture",
        source_session_id=uuid4(),
        source_seq=0,
        mode=mode,
        replay_run_id=run,
        observed_at=when,
        ingested_at=CLOCK,
    )


def result(score=0.85, intrusion=True):
    return Prediction(
        flow_id=uuid4(),
        model_id="fixture",
        model_version=MODEL,
        score=score,
        threshold=0.5,
        is_intrusion=intrusion,
        inference_ms=0,
        experimental=False,
    )


def person(count):
    return PersonCount(
        camera_session_id=uuid4(),
        count=count,
        model_id="fixture",
        model_version=MODEL,
        inference_ms=0,
    )


@given(st.integers(min_value=0, max_value=10), st.integers(min_value=0, max_value=12))
def test_fusion_boundary_property(count, gap):
    prediction = event(result())
    vision = event(person(count), when=CLOCK - timedelta(seconds=gap))
    alert = correlate(prediction, vision, CLOCK, FusionPolicy())
    assert (alert is not None) == (count >= 5 and gap <= 5)


def test_prediction_preserves_independent_alert_and_rejects_cross_mode():
    observed = event(result())
    replay = event(person(5), mode="replay", run=uuid4())
    assert correlate(observed, replay, CLOCK, FusionPolicy()) is None
    assert correlate(event(result(0.8499)), event(person(5)), CLOCK, FusionPolicy()) is None
    assert (
        correlate(event(result(intrusion=False)), event(person(5)), CLOCK, FusionPolicy()) is None
    )
    assert (
        correlate(
            observed, event(person(5), when=CLOCK + timedelta(seconds=2)), CLOCK, FusionPolicy()
        )
        is None
    )
    alert = derive_network(observed, CLOCK, FusionPolicy())
    assert alert is not None and alert.payload.category == "network"
    assert alert.event_id == derive_network(observed, CLOCK, FusionPolicy()).event_id


def test_bidirectional_observation_units_and_repeated_drain():
    table = FlowAccumulator()
    left, right = (b"abcd", 10101), (b"efgh", 443)
    table.ingest(PacketHeader(left, right, 6, 2), 12.0, CLOCK)
    table.ingest(PacketHeader(right, left, 6, 18), 12.125, CLOCK)
    assert table.drain(13) == []
    flows = table.drain(18)
    assert len(flows) == 1 and flows[0].observation().features.vector() == (125000, 1, 1, 443)
    assert table.drain(19) == []


def test_flow_health_recovers_only_after_accepted_observations():
    from sentinelfusion.domain import SensorStatus

    table = FlowAccumulator()
    statuses = []
    packet = PacketHeader((b"abcd", 3512), (b"efgh", 443), 17, 0)

    def emit(source, payload, observed):
        if isinstance(payload, SensorStatus):
            statuses.append((payload.state, payload.dropped))
        return True

    table.dropped = 1
    table.flush("windows-flow", 1, emit)
    table.ingest(packet, 2, CLOCK)
    table.flush("windows-flow", 8, emit)
    table.flush("windows-flow", 12, emit)
    assert statuses == [("degraded", 1)]
    table.ingest(packet, 13, CLOCK)
    table.flush("windows-flow", 19, lambda *args: False)
    table.flush("windows-flow", 20, emit)
    assert statuses[-1] == ("degraded", 2)
    table.ingest(packet, 25, CLOCK)
    table.flush("windows-flow", 31, emit)
    assert statuses == [("degraded", 1), ("degraded", 2), ("ready", 2)]


def test_header_decoder_uses_transport_metadata_only():
    header = bytes(12) + b"\x08\x00" + bytes([0x45]) + bytes(8) + bytes([17])
    header += bytes(2) + b"\x7f\x00\x00\x01" * 2 + struct.pack("!HH", 4321, 4444) + bytes(4)
    result = transport_header(header)
    assert result is not None and result.destination[1] == 4444 and result.protocol == 17
    assert transport_header(header[:21]) is None


def token(scope):
    store = data_store(load_settings())
    try:
        return store.issue(scope)
    finally:
        store.close()


def paired(client: TestClient):
    code = token("pairing")
    response = client.post("/api/v1/session", headers=ORIGIN, json={"code": code})
    assert response.status_code == 200


def test_phone_and_simulation_are_operator_scoped_and_isolated(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "sentinelfusion.phone.publish", lambda topic, test: sent.append(test) is None
    )
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get("/api/v1/windows/traffic").status_code == 401
        assert client.get("/api/v1/phone").status_code == 401
        paired(client)
        assert client.post("/api/v1/phone/prepare").status_code == 403
        assert client.post("/api/v1/phone/test", headers=ORIGIN).status_code == 409
        topic = client.post("/api/v1/phone/prepare", headers=ORIGIN).json()
        assert topic["topic"].startswith("sf-") and not topic["enabled"]
        assert client.post("/api/v1/phone/enable", headers=ORIGIN).json()["enabled"]
        example = client.post("/api/v1/alerts/simulate", headers=ORIGIN).json()
        assert example["mode"] == "test" and example["payload"]["score"] is None
        assert example["payload"]["category"] == "service_review"
        assert client.get("/api/v1/alerts?mode=test").json()["events"]
        assert not client.get("/api/v1/alerts?mode=live").json()["events"]
        assert not sent
        assert client.post("/api/v1/phone/test", headers=ORIGIN).status_code == 200
        for _ in range(50):
            if client.get("/api/v1/phone").json()["result"] == "Accepted by ntfy":
                break
            time.sleep(0.01)
        assert sent == [True]
        assert client.post("/api/v1/phone/test", headers=ORIGIN).status_code == 409
        assert not client.post("/api/v1/phone/disable", headers=ORIGIN).json()["topic"]


def test_live_rule_sends_once_after_commit(monkeypatch):
    import asyncio

    sent = []
    monkeypatch.setattr(
        "sentinelfusion.phone.publish", lambda topic, test: sent.append(test) is None
    )

    async def verify():
        rt = Runtime(load_settings())
        await rt.start()
        try:
            rt.phone.configure("prepare")
            rt.phone.configure("enable")
            rt._review_port(443)
            rt._review_port(23)
            rt._review_port(23)
            await rt.queue.join()
            assert rt.phone.delivery is not None
            await rt.phone.delivery
            assert sent == [False]
            assert len(rt.store.recent("alert", "live", None)) == 1
        finally:
            await rt.close()

    asyncio.run(verify())


def test_packet_window_size_expiry_and_service_context(monkeypatch):
    from sentinelfusion.network.traffic import Traffic, review_reason

    clock = 101.0
    monkeypatch.setattr("sentinelfusion.network.traffic.time.time", lambda: clock)
    traffic = Traffic()
    for _ in range(300):
        traffic.packet(
            100,
            bytes([192, 0, 2, 1]),
            bytes([198, 51, 100, 1]),
            42000,
            443,
            6,
            16,
            98,
            "",
            "",
            True,
        )
    snap = traffic.snapshot()
    assert len(snap["packets"]) == 256 and snap["seen_packets"] == 300
    assert snap["packets"][0]["bytes"] == 98
    assert review_reason(443) is None and "Telnet" in review_reason(23)
    clock += 61
    assert not traffic.snapshot()["packets"]


def test_app_watch_requires_an_observed_process_and_resets():
    from sentinelfusion.network.traffic import Traffic

    traffic = Traffic()
    traffic.inventory_at = time.monotonic()
    traffic.inventory = {"connections": [{"process": "ExampleApp"}]}
    with pytest.raises(ValueError):
        traffic.watch_app("unknown", True)
    traffic.watch_app("ExampleApp", True)
    assert traffic.snapshot()["watched_apps"] == ["exampleapp"]
    traffic.watch_app("ExampleApp", False)
    assert not traffic.snapshot()["watched_apps"]


def test_windows_counter_restarts_after_disconnect_and_pins_device(monkeypatch):
    import asyncio

    from sentinelfusion.network import windows

    devices = iter(["original", "original", "replacement"])
    attempts = []
    events = []

    async def scope(interface):
        return next(devices), frozenset({"127.0.0.1"})

    async def session(interface, emit):
        attempts.append(interface)
        if len(attempts) == 1:
            raise BrokenPipeError
        emit(
            "windows-sensor",
            InterfaceSample(interface=interface, interval_s=1, bytes_received=7, bytes_sent=4),
            CLOCK,
        )

    async def pause(delay):
        assert delay == 5

    monkeypatch.setattr(windows, "capture_scope", scope)
    monkeypatch.setattr(windows, "_counter_session", session)
    monkeypatch.setattr(windows.asyncio, "sleep", pause)
    asyncio.run(
        windows.windows_counters("selected", lambda source, row, at: events.append(row) is None)
    )
    assert attempts == ["selected", "selected"]
    assert events[0].reason == "counter_disconnected_retrying"
    assert events[1].bytes_received == 7
    assert events[-1].reason == "interface_changed_restart_monitor"


def test_windows_capture_pipeline_delivers_header_and_frame_length(tmp_path, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from sentinelfusion.network import windows
    from sentinelfusion.network.traffic import Traffic

    for binary in ("tshark.exe", "dumpcap.exe"):
        (tmp_path / binary).touch()
    monkeypatch.setattr(windows.shutil, "which", lambda name: str(tmp_path / name))

    captures = 0
    filters = []
    after_first = iter(([], ["127.0.0.2"]))

    async def scope(mode, interface):
        import json

        if captures >= 2:
            return json.dumps({"guid": str(uuid4()), "loopback": False, "addresses": ["127.0.0.1"]})
        addresses = next(after_first) if captures == 1 else ["127.0.0.1"]
        return json.dumps({"guid": "loopback", "loopback": True, "addresses": addresses})

    async def retry(delay):
        assert delay == 8

    async def listing():
        return b"1. \\Device\\NPF_Loopback (Adapter for loopback)", b""

    @asynccontextmanager
    async def provider(*args, **kwargs):
        nonlocal captures
        stream = asyncio.StreamReader()
        if "-f" in args:
            filters.append(args[args.index("-f") + 1])
            captures += 1
            stamp = int(time.time()) - 6
            frame = bytes(12) + bytes.fromhex("080045") + bytes(8) + bytes([17]) + bytes(2)
            frame += bytes([127, 0, 0, 1, 127, 0, 0, 2]) + struct.pack("!HH", 50000, 443)
            stream.feed_data(struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 96, 1))
            stream.feed_data(struct.pack("<IIII", stamp, 0, len(frame), 94) + frame)
        stream.feed_eof()
        yield SimpleNamespace(stdout=stream, communicate=listing, returncode=0)

    monkeypatch.setattr(windows.asyncio, "sleep", retry)
    monkeypatch.setattr(windows, "adapter_info", scope)
    monkeypatch.setattr(windows, "process", provider)
    view, events = Traffic(), []
    asyncio.run(
        windows.windows_flows("local", lambda src, row, at: events.append(row) is None, view)
    )
    assert captures == 2
    assert filters == ["(host 127.0.0.1) and (tcp or udp)", "(host 127.0.0.2) and (tcp or udp)"]
    assert events[-1].reason == "interface_changed_restart_monitor"
    assert view.snapshot()["seen_packets"] == 2
    packet = view.snapshot()["packets"][0]
    assert packet["bytes"] == 94 and not packet["outbound"] and packet["protocol"] == "UDP"
    assert view.snapshot()["packets"][1]["outbound"]
    assert any(isinstance(row, FlowObservation) for row in events)


def test_ephemeral_chrome_sharing_and_revocation():
    with TestClient(create_app(), base_url="http://localhost") as client:
        pair_path, ingest = "/api/v1/chrome/token", "/api/v1/ingest/chrome"
        assert client.post(pair_path, headers=ORIGIN).status_code == 401
        paired(client)
        assert client.post(pair_path).status_code == 403
        key = client.post(pair_path, headers=ORIGIN).json()["token"]
        headers = {"Authorization": "Bearer " + key}
        site = {"state": "active", "hostname": "www.youtube.com"}
        assert client.post(ingest, json=site).status_code == 401
        assert (
            client.post(
                ingest, json={**site, "url": "/watch?v=private"}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                ingest, json={**site, "hostname": "www.youtube.com/private"}, headers=headers
            ).status_code
            == 422
        )
        assert client.post(ingest, json=site, headers=headers).is_success
        assert client.get("/api/v1/state").json()["browser"]["hostname"] == site["hostname"]
        assert client.post(ingest, json={"state": "dashboard"}, headers=headers).is_success
        assert client.get("/api/v1/state").json()["browser"]["status"] == "dashboard"
        assert site["hostname"] not in client.get("/api/v1/events").text
        assert client.post(ingest, json={"state": "idle"}, headers=headers).is_success
        assert client.get("/api/v1/state").json()["browser"]["hostname"] is None
        assert client.delete(pair_path, headers=ORIGIN).is_success
        assert client.post(ingest, json=site, headers=headers).status_code == 401
        assert client.get("/api/v1/state").json()["browser"]["status"] == "disabled"


def test_tab_measurements_are_scoped_ephemeral_and_strict(monkeypatch):
    from sentinelfusion.browser_activity import BrowserActivity, SiteUpdate

    clock = 1000.0
    monkeypatch.setattr("sentinelfusion.browser_activity.time.monotonic", lambda: clock)
    sharing = BrowserActivity()
    sharing.pair("owner")
    counts = {"transfer_bytes": 1234, "measured": 2, "resources": 5}
    measured = SiteUpdate.model_validate(
        {"state": "active", "hostname": "example.org", "page": counts}
    )
    sharing.update(measured)
    sharing.update(SiteUpdate(state="dashboard"))
    assert sharing.snapshot()["page"] == measured.page
    sharing.update(SiteUpdate(state="active", hostname="second.test"))
    assert sharing.snapshot()["page"] is None
    sharing.update(measured)
    clock += 91
    assert sharing.snapshot()["page"] is None
    for invalid in ({"resources": 1}, {"measured": 0}, {"measured": True}, {"url": "private"}):
        with pytest.raises(ValueError):
            SiteUpdate.model_validate(
                {"state": "active", "hostname": "example.org", "page": counts | invalid}
            )
    with pytest.raises(ValueError):
        SiteUpdate.model_validate({"state": "idle", "page": counts})


def test_site_stream_tracks_changes_without_storing_hostname():
    with TestClient(create_app(), base_url="http://localhost") as client:
        paired(client)
        key = client.post("/api/v1/chrome/token", headers=ORIGIN).json()["token"]
        with client.websocket_connect(
            "ws://localhost/api/v1/stream?mode=live&watch_site=true", headers=ORIGIN
        ) as sock:
            assert sock.receive_json()["browser"]["status"] == "awaiting"
            for host in ("first.test", "second.test"):
                assert (
                    client.post(
                        "/api/v1/ingest/chrome",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"state": "active", "hostname": host},
                    ).status_code
                    == 200
                )
                update = sock.receive_json()
                assert update["type"] == "browser" and update["browser"]["hostname"] == host
            assert client.delete("/api/v1/chrome/token", headers=ORIGIN).status_code == 200
            assert sock.receive_json()["browser"]["hostname"] is None
            assert client.get("/api/v1/events?mode=live").json()["events"] == []


def test_chrome_heartbeat_expiry(monkeypatch):
    from sentinelfusion.browser_activity import BrowserActivity, SiteUpdate

    clock = 100
    monkeypatch.setattr("sentinelfusion.browser_activity.time.monotonic", lambda: clock)
    sharing = BrowserActivity()
    key = sharing.pair("operator")
    sharing.update(SiteUpdate(state="active", hostname="example.org"))
    clock += 13
    assert sharing.snapshot()["status"] == "dashboard"
    assert sharing.snapshot()["hostname"] == "example.org"
    clock += 67
    sharing.update(SiteUpdate(state="dashboard"))
    clock += 11
    assert sharing.snapshot()["hostname"] is None
    clock += 90
    assert sharing.snapshot()["status"] == "stale"
    clock += 8 * 3600
    assert not sharing.accepts(key) and sharing.snapshot()["status"] == "disabled"


def test_windows_adapter_controls_require_operator_and_named_scope(monkeypatch):
    async def names(mode):
        return "Allowed adapter"

    monkeypatch.setattr("sentinelfusion.api.app.adapter_info", names)
    path = "/api/v1/windows/monitor"
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get("/api/v1/windows/interfaces").status_code == 401
        assert (
            client.put(path, headers=ORIGIN, json={"interface": "unspecified"}).status_code == 401
        )
        paired(client)
        assert client.get("/api/v1/windows/interfaces").json()["interfaces"] == ["Allowed adapter"]
        assert client.put(path, json={"interface": "Allowed adapter"}).status_code == 403
        assert client.put(path, headers=ORIGIN, json={"interface": "other"}).status_code == 422
        assert client.get("/api/v1/state").json()["windows_interface"] == ""


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("link", [0, 1, 108])
def test_windows_header_projection_and_scope(order, link):
    from sentinelfusion.network.windows import CaptureStream

    left, right = bytes([192, 0, 2, 1]), bytes([198, 51, 100, 1])
    table = FlowAccumulator()
    data = struct.pack(order + "IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 96, link)
    for src, dst, sport, dport, flags, micros in (
        (left, right, 12345, 443, 2, 0),
        (right, left, 443, 12345, 18, 125000),
    ):
        frame = bytes(12) + bytes.fromhex("0800") if link == 1 else struct.pack(order + "I", 2)
        frame += bytes([0x45]) + bytes(8) + bytes([6]) + bytes(2) + src + dst
        frame += struct.pack("!HH", sport, dport) + bytes(8) + bytes([0x50, flags])
        data += struct.pack(order + "IIII", 100, micros, len(frame), 100) + frame
    assert not list(CaptureStream(set()).feed(data))
    decoder = CaptureStream({left})
    for byte in data:
        for stamp, packet, size, source_mac, destination_mac in decoder.feed(bytes([byte])):
            assert size == 100 and bool(source_mac and destination_mac) == (link == 1)
            table.ingest(packet, stamp, CLOCK)
    assert table.drain(106)[0].observation().features.vector() == (125000, 1, 1, 443)
    with pytest.raises(ValueError):
        list(decoder.feed(struct.pack(order + "IIII", 100, 0, 10000, 10000)))


def test_pairing_origin_and_replay_persistence_through_restart():
    code = token("pairing")
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get("/api/v1/state").status_code == 401
        assert (
            client.post(
                "/api/v1/session",
                headers={"Origin": "https://example.invalid"},
                json={"code": code},
            ).status_code
            == 403
        )
        assert (
            client.post("/api/v1/session", headers=ORIGIN, json={"code": code}).status_code == 200
        )
        assert (
            client.post("/api/v1/session", headers=ORIGIN, json={"code": code}).status_code == 401
        )
        assert client.get("/api/v1/schema").json()["info"]["title"] == "SentinelFusion"
        replay = {
            "run_id": str(uuid4()),
            "events": [
                {
                    "at": CLOCK.isoformat(),
                    "payload": {
                        "kind": "interface_sample",
                        "interface": "offline-fixture",
                        "interval_s": 1,
                        "bytes_received": 310,
                        "bytes_sent": 20,
                    },
                }
            ],
        }
        for _ in range(2):
            assert client.post("/api/v1/replay", headers=ORIGIN, json=replay).status_code == 202
        for _ in range(40):
            if client.get("/api/v1/events?mode=replay").json()["events"]:
                break
            time.sleep(0.025)
        assert client.get("/api/v1/events?mode=live").json()["events"] == []
        with client.websocket_connect(
            "ws://localhost/api/v1/stream?mode=replay", headers=ORIGIN
        ) as socket:
            streamed = socket.receive_json()
            assert (
                streamed["type"] == "events" and streamed["events"][0]["event"]["mode"] == "replay"
            )
        cookie = client.cookies.get("sentinelfusion_session")
    with TestClient(create_app(), base_url="http://localhost") as restarted:
        restarted.cookies.set("sentinelfusion_session", cookie)
        rows = restarted.get("/api/v1/events?mode=replay").json()["events"]
        assert len(rows) == 1 and rows[0]["event"]["payload"]["bytes_received"] == 310
        cursor = rows[0]["cursor"]
        assert restarted.get(f"/api/v1/events?mode=replay&cursor={cursor}").json()["events"] == []


def test_archive_counts_require_matching_manifests_and_valid_counts():
    settings = load_settings()
    state = settings.state_dir
    publish(
        state / "models",
        "fixture",
        {
            "algorithm": "logistic",
            "threshold": 0.65,
            "calibration": (1, 0),
            "release": "experimental",
            "created_at": CLOCK.isoformat(),
            "dataset_sha256": MODEL,
            "license": "synthetic test fixture",
        },
        {"mean": [0] * 4, "scale": [1] * 4, "coef": [0] * 4, "intercept": 3},
    )
    manifest = load_model(state / "models", "fixture", True).manifest
    directory = state / "reports"
    directory.mkdir()
    path = directory / "alert-policy-v1.json"
    assert evaluation_counts(state, [manifest]) == {}
    counts = {"tn": 7, "fp": 1, "fn": 2, "tp": 3}
    item = {
        "sha256": manifest.sha256,
        "threshold": manifest.threshold,
        "test": {"rows": 13, "benign": 8, "positive": 5, "eligible": counts},
    }
    report = {"version": 1, "dataset_sha256": MODEL, "models": {"fixture": item}}
    path.write_text(json.dumps(report))
    assert evaluation_counts(state, [manifest])["fixture"].model_dump() == counts
    for field, value in (("threshold", 0.4), ("sha256", "b" * 64), ("dataset_sha256", "c" * 64)):
        assert evaluation_counts(state, [manifest.model_copy(update={field: value})]) == {}
    counts["tp"] = -1
    path.write_text(json.dumps(report))
    assert evaluation_counts(state, [manifest]) == {}
    path.write_text("invalid")
    assert evaluation_counts(state, [manifest]) == {}


@pytest.mark.parametrize("mode", ["live", "replay"])
@pytest.mark.parametrize("person_first", [True, False])
def test_weak_flags_retained_without_automatic_alerts_or_correlation(mode, person_first):
    settings = load_settings()
    models = settings.state_dir / "models"
    publish(
        models,
        "fixture",
        {
            "algorithm": "logistic",
            "threshold": 0.65,
            "calibration": (1, 0),
            "release": "experimental",
            "created_at": CLOCK.isoformat(),
            "dataset_sha256": MODEL,
            "license": "synthetic test fixture",
        },
        {"mean": [0] * 4, "scale": [1] * 4, "coef": [0] * 4, "intercept": 3},
    )
    model = load_model(models, "fixture", allow_experimental=True)
    now = datetime.now(UTC)
    run = uuid4() if mode == "replay" else None
    count = person(5)
    runtime = Runtime(settings)

    def process(payload):
        sample = event(payload, when=now, mode=mode, run=run).model_copy(
            update={"ingested_at": now}
        )
        return runtime._process(sample, model, count.camera_session_id)

    def sample(forward, duration):
        return FlowObservation(
            protocol="UDP",
            features=FlowFeatures(
                duration_us=duration,
                packets_forward=forward,
                packets_backward=0,
                destination_port=443,
            ),
        )

    try:
        if person_first:
            assert not process(count)
        assert not process(sample(1, 0))
        assert not process(sample(2, 0))
        if not person_first:
            assert not process(count)
        rows = runtime.store.recent("intrusion_prediction", mode, run)
        assert [row.payload.review_only for row in rows] == ["zero_duration", "single_packet"]
        assert all(row.payload.is_intrusion for row in rows)
        assert not runtime.store.recent("alert", mode, run)
        # A multi-packet one-way flow can still be important. No return packet is required.
        alerts = process(sample(2, 1200))
        assert {a.payload.category for a in alerts} == {"network", "correlated"}
        assert "UDP port 443" in alerts[0].payload.explanation
        assert (
            runtime.store.recent("intrusion_prediction", mode, run)[0].payload.review_only is None
        )
    finally:
        runtime.store.close()


def test_archived_replay_scores_only_held_out_rows_with_no_live_model():
    settings = load_settings()
    source = settings.state_dir / "data/prepared.npz"
    source.parent.mkdir(parents=True)
    np.savez_compressed(
        source,
        features=np.array([[index + 1, 1, 1, 443] for index in range(9)], dtype=np.uint64),
        family=np.array([0, 1, 0, 0, 1, 0, 1, 0, 1], dtype=np.uint16),
        split=np.array([0, 0, 1, 2, 2, 2, 2, 2, 2], dtype=np.uint8),
    )
    publish(
        settings.state_dir / "models",
        "xgboost",
        {
            "algorithm": "logistic",
            "threshold": 0.65,
            "calibration": (1, 0),
            "release": "validated",
            "created_at": CLOCK.isoformat(),
            "dataset_sha256": digest(source),
            "license": "synthetic test fixture",
        },
        {"mean": [0] * 4, "scale": [1] * 4, "coef": [0] * 4, "intercept": 3},
    )
    endpoint = "/api/v1/replay/archived"
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.post(endpoint, headers=ORIGIN).status_code == 401
        paired(client)
        assert client.post(endpoint).status_code == 403
        response = client.post(endpoint, headers=ORIGIN)
        assert response.status_code == 202
        result = response.json()
        assert result["queued"] == 6 and result["model_id"] == "xgboost"
        for _ in range(80):
            rows = client.get("/api/v1/events?mode=replay").json()["events"]
            if len(rows) >= 12:
                break
            time.sleep(0.025)
        events = [row["event"] for row in rows]
        flows = [
            item["payload"] for item in events if item["payload"]["kind"] == "flow_observation"
        ]
        assert sorted(flow["features"]["duration_us"] for flow in flows) == list(range(4, 10))
        assert all(flow["protocol"] is None for flow in flows)
        predictions = [item for item in events if item["payload"]["kind"] == "intrusion_prediction"]
        assert len(predictions) == 6
        assert all(item["replay_run_id"] == result["run_id"] for item in events)
        assert client.get("/api/v1/state").json()["network_model"] is None
        assert client.get("/api/v1/events?mode=live").json()["events"] == []
        source.write_bytes(b"different file")
        assert client.post(endpoint, headers=ORIGIN).status_code == 409


def test_windows_scope_size_and_vision_unavailable(monkeypatch):
    monkeypatch.setenv("WINDOWS_INGEST_ENABLED", "true")
    monkeypatch.setenv("VISION_ENABLED", "true")
    with TestClient(create_app(), base_url="http://localhost") as client:
        paired(client)
        assert client.get("/api/v1/readiness").status_code == 503
        assert client.post("/api/v1/vision/session", headers=ORIGIN).status_code == 503
        assert client.post("/api/v1/ingest/windows").status_code == 401
        headers = {"Authorization": f"Bearer {token('sensor')}"}
        assert (
            client.post("/api/v1/ingest/windows", headers=headers, content=b"x" * 4097).status_code
            == 413
        )
        counters = {
            "event_id": str(uuid4()),
            "observed_at": datetime.now(UTC).isoformat(),
            "sample": {
                "interface": "fixture",
                "interval_s": 1,
                "bytes_received": 25,
                "bytes_sent": 50,
            },
        }
        assert (
            client.post("/api/v1/ingest/windows", headers=headers, json=counters).status_code == 202
        )
        assert client.get("/api/v1/state").json()["windows"] == "ready"


@pytest.mark.parametrize("person_first", [True, False])
def test_historical_replay_alerts_survive_restart_without_crossing_live_mode(person_first):
    settings = load_settings()
    models = settings.state_dir / "models"
    publish(
        models,
        "fixture",
        {
            "algorithm": "logistic",
            "threshold": 0.65,
            "calibration": (1, 0),
            "release": "experimental",
            "created_at": CLOCK.isoformat(),
            "dataset_sha256": MODEL,
            "license": "synthetic test fixture",
        },
        {"mean": [0] * 4, "scale": [1] * 4, "coef": [0] * 4, "intercept": 3},
    )
    model = load_model(models, "fixture", allow_experimental=True)
    flow = FlowObservation(
        protocol="TCP",
        features=FlowFeatures(
            duration_us=125000, packets_forward=1, packets_backward=1, destination_port=443
        ),
    )
    payloads = [person(5), flow] if person_first else [flow, person(5)]
    run = uuid4()
    runtime = Runtime(settings)
    try:
        for offset, payload in enumerate(payloads):
            observed_at = CLOCK + timedelta(seconds=offset)
            observation = event(payload, when=observed_at, mode="replay", run=run).model_copy(
                update={"ingested_at": datetime.now(UTC)}
            )
            runtime._process(observation, model, None)
            runtime._process(observation, model, None)
        later = event(flow, when=CLOCK + timedelta(seconds=3), mode="replay", run=run)
        runtime._process(later.model_copy(update={"ingested_at": datetime.now(UTC)}), model, None)
    finally:
        runtime.store.close()
    restarted = data_store(settings)
    try:
        alerts = restarted.page("replay", None, 20, "alert").events
        assert {row.event.payload.category for row in alerts} == {"network", "correlated"}
        assert len(alerts) == 2
        assert all(row.event.replay_run_id == run for row in alerts)
        assert restarted.page("live", None, 20, "alert").events == []
    finally:
        restarted.close()


def test_queue_reports_saturation(monkeypatch):
    monkeypatch.setenv("EVENT_QUEUE_CAPACITY", "8")
    runtime = Runtime(load_settings())
    try:
        sample = InterfaceSample(interface="fixture", interval_s=1, bytes_received=1, bytes_sent=2)
        for _ in range(8):
            assert runtime.emit("fixture", sample, CLOCK)
        assert not runtime.emit("fixture", sample, CLOCK)
        assert runtime.dropped == 1
    finally:
        runtime.store.close()


def test_invalid_image_rejected():
    with pytest.raises(ValueError, match="supported JPEG or PNG"):
        load_rgb(b"this is not a camera frame")
