"""Packet attribution and byte reconciliation against synthetic socket tables."""

import ipaddress

from sentinelfusion.network.traffic import Traffic

LOCAL = "192.0.2.2"
PEER = "198.51.100.42"


def owner_table(tcp=(), udp=(), sampled=100):
    return {
        "method": "Windows TCP table",
        "addresses": [LOCAL, "2001:db8::5"],
        "connections": list(tcp),
        "udp": list(udp),
        "udp_available": True,
        "sampled_ms": sampled * 1000,
    }


def binding(name, address=LOCAL, port=54200):
    return {"local_ip": address, "local_port": port, "process": name}


def send(
    view, stamp=100, protocol=6, size=59, outbound=True, remote_port=443, local=LOCAL, peer=PEER
):
    left = ipaddress.ip_address(local).packed
    right = ipaddress.ip_address(peer).packed
    endpoints = (left, right, 54200, remote_port) if outbound else (right, left, remote_port, 54200)
    view.packet(stamp, *endpoints, protocol, 0, size, "", "", outbound)


def test_exact_bidirectional_tcp_socket_and_unmatched_frames(monkeypatch):
    monkeypatch.setattr("sentinelfusion.network.traffic.time.time", lambda: 101)
    view = Traffic()
    row = {**binding("App"), "remote_ip": PEER, "remote_port": 443}
    view._index_owners(owner_table(tcp=[row]))
    send(view, outbound=False, size=113)
    send(view)
    send(view, remote_port=80)
    send(view, peer="198.51.100.28")
    send(view, protocol=17)
    view._index_owners(owner_table(tcp=[row, {**row, "process": "Other"}]))
    send(view)
    snap = view.snapshot()
    assert [p["process"] for p in snap["packets"]] == [None] * 4 + ["App", "App"]
    assert snap["app_usage"] == [
        {"process": None, "packets": 4, "tx": 236, "rx": 0},
        {"process": "App", "packets": 2, "tx": 59, "rx": 113},
    ]


def test_udp_single_bind_family_and_conflicting_owners(monkeypatch):
    monkeypatch.setattr("sentinelfusion.network.traffic.time.time", lambda: 101)
    view = Traffic()
    view._index_owners(owner_table(udp=[binding("Browser", "0.0.0.0"), binding("Other", "::")]))
    send(view, protocol=17, outbound=False)
    send(view, protocol=17, local="2001:db8::5", peer="2001:db8::10")
    send(view, protocol=17, local="192.0.2.9")
    view._index_owners(owner_table(udp=[binding("Other", "0.0.0.0"), binding("Browser")]))
    send(view, protocol=17)
    view._index_owners(owner_table(udp=[binding("Browser")]))
    send(view, protocol=17)
    assert [p["process"] for p in view.packets] == ["Browser", None, None, "Other", "Browser"]


def test_usage_expires_and_bypasses_packet_row_limit(monkeypatch):
    now = 100
    monkeypatch.setattr("sentinelfusion.network.traffic.time.time", lambda: now)
    view = Traffic()
    view._index_owners(owner_table(udp=[binding("App")]))
    for _ in range(301):
        send(view, protocol=17, size=100)
    now = 119
    send(view, now, protocol=17, size=80)
    assert view.packets[0]["process"] is None
    view._index_owners(owner_table(udp=[binding("Reassigned")], sampled=119))
    send(view, 118, protocol=17, size=80)
    assert view.packets[0]["process"] is None
    send(view, now, protocol=17, size=70)
    snap = view.snapshot()
    assert len(snap["packets"]) == 256
    assert snap["app_window_s"] == 30
    assert sum(r["packets"] for r in snap["app_usage"]) == 304
    assert snap["app_usage"][0] == {"process": "App", "packets": 301, "tx": 30100, "rx": 0}
    now = 130
    assert [r["process"] for r in view.snapshot()["app_usage"]] == [None, "Reassigned"]
    now = 150
    assert not view.snapshot()["app_usage"]
    assert not view._usage
