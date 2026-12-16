from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class ConfigurationError(Exception):
    """Configuration could not be loaded or safely applied."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    app_profile: Literal["local", "container"] = "local"
    app_host: Literal["127.0.0.1", "0.0.0.0"] = "127.0.0.1"
    app_port: Annotated[int, Field(ge=1024, le=65535)] = 8000
    log_level: LogLevel = "INFO"
    state_dir: Path = Path.home() / ".local/state/sentinelfusion"
    frontend_dir: Path = Path("frontend/dist")

    network_sensor_enabled: bool = False
    network_interface: Annotated[str, Field(max_length=128)] = ""
    flow_capture_enabled: bool = False
    windows_ingest_enabled: bool = False
    windows_interface: Annotated[str, Field(max_length=128)] = ""
    windows_flows_enabled: bool = False
    network_model_id: str = ""
    allow_experimental_network_model: bool = False
    vision_enabled: bool = False
    vision_device: Literal["auto", "cpu", "cuda"] = "auto"
    vision_model_id: Literal["ssdlite-coco", "ssdlite-experimental"] = "ssdlite-coco"
    vision_threshold: Annotated[float, Field(gt=0, lt=1)] = 0.55
    person_count_threshold: Annotated[int, Field(ge=1, le=300)] = 5
    intrusion_confidence_threshold: Annotated[float, Field(gt=0, le=1)] = 0.85
    correlation_window_seconds: Annotated[float, Field(gt=0, le=60)] = 5.0
    sensor_freshness_seconds: Annotated[float, Field(gt=0, le=120)] = 10.0
    alert_cooldown_seconds: Annotated[float, Field(ge=0, le=3600)] = 30.0
    event_queue_capacity: Annotated[int, Field(ge=8, le=4096)] = 1024
    event_retention_days: Annotated[int, Field(ge=1, le=30)] = 7
    max_events: Annotated[int, Field(ge=100, le=100_000)] = 20_000
    remote_notifications_enabled: bool = False
    telemetry_export_enabled: bool = False

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        expected_host = "127.0.0.1" if self.app_profile == "local" else "0.0.0.0"
        if self.app_host != expected_host:
            message = f"APP_HOST must be {expected_host} for the {self.app_profile} profile"
            raise ValueError(message)

        if self.network_sensor_enabled and not self.network_interface:
            raise ValueError("NETWORK_SENSOR_ENABLED requires an explicit NETWORK_INTERFACE")
        if self.flow_capture_enabled and not self.network_sensor_enabled:
            raise ValueError("FLOW_CAPTURE_ENABLED requires NETWORK_SENSOR_ENABLED")
        if self.windows_flows_enabled and (not self.windows_interface or self.flow_capture_enabled):
            raise ValueError("Select one Windows interface and one flow sensor at a time")
        if self.remote_notifications_enabled or self.telemetry_export_enabled:
            raise ValueError(
                "External notifications require setup in the paired dashboard. Generic telemetry export is unavailable."
            )
        if self.sensor_freshness_seconds < self.correlation_window_seconds:
            raise ValueError("SENSOR_FRESHNESS_SECONDS must cover CORRELATION_WINDOW_SECONDS")
        return self

    def check_runtime(self) -> None:
        if self.app_profile == "container" and not (
            Path("/.dockerenv").is_file() or Path("/run/.containerenv").is_file()
        ):
            message = "APP_PROFILE=container requires a container. Use the local profile in WSL."
            raise ConfigurationError(message)


def load_settings() -> Settings:
    try:
        settings = Settings()
    except ValidationError as exc:
        issues = [
            f"{'.'.join(str(part).upper() for part in issue['loc']) or 'SETTINGS'}: {issue['msg']}"
            for issue in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        raise ConfigurationError("\n".join(issues)) from None
    except OSError, UnicodeError:
        raise ConfigurationError("Could not read the local .env configuration.") from None
    settings.check_runtime()
    return settings
