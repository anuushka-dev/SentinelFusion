from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from sentinelfusion.network.features import FlowFeatures

Mode = Literal["live", "replay", "test"]
Health = Literal["ready", "degraded", "unavailable", "disabled", "stale"]
Nonnegative = Annotated[int, Field(ge=0, le=2**63 - 1)]
Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class InterfaceSample(Payload):
    kind: Literal["interface_sample"] = "interface_sample"
    interface: Annotated[str, Field(min_length=1, max_length=128)]
    interval_s: Annotated[float, Field(gt=0, le=60)]
    bytes_received: Nonnegative
    bytes_sent: Nonnegative
    packets_received: Nonnegative | None = None
    packets_sent: Nonnegative | None = None


class FlowObservation(Payload):
    kind: Literal["flow_observation"] = "flow_observation"
    protocol: Literal["TCP", "UDP"] | None = None
    features: FlowFeatures


class Prediction(Payload):
    kind: Literal["intrusion_prediction"] = "intrusion_prediction"
    flow_id: UUID
    model_id: Identifier
    model_version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    score: Probability
    threshold: Probability
    is_intrusion: bool
    # is_intrusion preserves the raw threshold decision, including for old stored events.
    review_only: Literal["single_packet", "zero_duration"] | None = None
    inference_ms: Annotated[float, Field(ge=0)]
    experimental: bool


class PersonCount(Payload):
    kind: Literal["person_count"] = "person_count"
    camera_session_id: UUID
    count: Annotated[int, Field(ge=0, le=300)]
    model_id: Identifier
    model_version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    inference_ms: Annotated[float, Field(ge=0)]


class SensorStatus(Payload):
    kind: Literal["sensor_status"] = "sensor_status"
    component: Literal["network", "flows", "vision", "windows"]
    state: Health
    reason: Identifier
    dropped: Nonnegative = 0
    camera_session_id: UUID | None = None


class Alert(Payload):
    kind: Literal["alert"] = "alert"
    category: Literal["network", "correlated", "service_review", "app_review"]
    severity: Literal["warning", "high"]
    score: Probability | None
    evidence: Annotated[tuple[UUID, ...], Field(min_length=1, max_length=2)]
    explanation: str
    policy: Literal["temporal-1", "service-review-1", "app-review-1", "flow-evidence-1"] = (
        "temporal-1"
    )


class ServiceObservation(Payload):
    kind: Literal["service_observation"] = "service_observation"
    remote_port: Literal[21, 23]


class WatchedAppObservation(Payload):
    kind: Literal["watched_app"] = "watched_app"


EventPayload = Annotated[
    InterfaceSample
    | FlowObservation
    | Prediction
    | PersonCount
    | SensorStatus
    | Alert
    | ServiceObservation
    | WatchedAppObservation,
    Field(discriminator="kind"),
]


class Event(Payload):
    schema_version: Literal[1] = 1
    event_id: UUID
    source_id: Identifier
    source_session_id: UUID
    source_seq: Nonnegative
    mode: Mode
    replay_run_id: UUID | None = None
    observed_at: AwareDatetime
    ingested_at: AwareDatetime
    payload: EventPayload

    @model_validator(mode="after")
    def validate_mode(self) -> Event:
        if (self.mode == "live") != (self.replay_run_id is None):
            raise ValueError("Replay or test requires a run ID and live events omit it")
        return self


class CommittedEvent(Payload):
    cursor: str
    event: Event


class Snapshot(Payload):
    events: list[CommittedEvent]
    cursor: str
    oldest_cursor: str


def age_s(mark: datetime, now: datetime) -> float:
    return (now - mark).total_seconds()
