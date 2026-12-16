import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sentinelfusion.api.app import create_app
from sentinelfusion.cli import main
from sentinelfusion.core.config import ConfigurationError, load_settings


def test_health_readiness_and_disabled_components() -> None:
    client = TestClient(create_app(), base_url="http://localhost")
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    assert client.get("/api/v1/readiness").status_code == 503

    with client:
        readiness = client.get("/api/v1/readiness")
        assert readiness.status_code == 200
        assert readiness.json() == {
            "status": "ready",
            "profile": "local",
            "components": {
                "network_sensor": "disabled",
                "vision": "disabled",
                "remote_notifications": "disabled",
                "telemetry_export": "disabled",
            },
        }

    assert client.get("/api/v1/readiness").status_code == 503


def test_only_local_hosts_and_health_routes() -> None:
    with TestClient(create_app(), base_url="http://localhost") as client:
        health = "/api/v1/health"
        assert client.get(health, headers={"Host": "example.invalid"}).status_code == 400
        assert client.get(health, headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert client.post(health).json()["code"] == "method_not_allowed"
        assert client.get("/api/v1/events").status_code == 401


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("APP_HOST", "0.0.0.0", "APP_HOST"),
        ("APP_PORT", "70000", "APP_PORT"),
        ("LOG_LEVEL", "TRACE", "LOG_LEVEL"),
        ("NETWORK_SENSOR_ENABLED", "true", "NETWORK_SENSOR_ENABLED"),
        ("FLOW_CAPTURE_ENABLED", "true", "FLOW_CAPTURE_ENABLED"),
        ("REMOTE_NOTIFICATIONS_ENABLED", "true", "External notifications"),
        ("TELEMETRY_EXPORT_ENABLED", "true", "telemetry export"),
    ],
)
def test_invalid_configuration_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, expected: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError, match=expected):
        create_app()


def test_real_dotenv_and_environment_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text("APP_PORT=8100\n", encoding="utf-8")
    assert load_settings().app_port == 8100
    monkeypatch.setenv("APP_PORT", "8200")
    assert load_settings().app_port == 8200


def test_container_profile_requires_container_markers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PROFILE", "container")
    monkeypatch.setenv("APP_HOST", "0.0.0.0")
    monkeypatch.setattr(Path, "is_file", lambda _path: False)
    with pytest.raises(ConfigurationError, match="requires a container"):
        load_settings()


def test_doctor_reports_safe_diagnostics(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["python_supported"] is True
    assert report["bind"] == "127.0.0.1:8000"
    assert report["deferred_features"] == "disabled"


def test_config_errors_do_not_echo_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_PORT", "private-value")
    assert main(["doctor"]) == 2
    error = capsys.readouterr().err
    assert "APP_PORT" in error
    assert "private-value" not in error


def test_serve_applies_local_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    options: dict[str, Any] = {}

    def run(_app: object, **kwargs: Any) -> None:
        options.update(kwargs)

    monkeypatch.setattr("sentinelfusion.cli.uvicorn.run", run)
    assert main(["serve"]) == 0
    assert options["host"] == "127.0.0.1"
    assert options["port"] == 8000
    assert options["proxy_headers"] is False
    assert options["access_log"] is False
