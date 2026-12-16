from dataclasses import dataclass
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from sentinelfusion.domain import Alert, Event, FlowObservation, PersonCount, Prediction, age_s


@dataclass(frozen=True)
class FusionPolicy:
    count_threshold: int = 5
    confidence_threshold: float = 0.85
    window_s: float = 5.0
    freshness_s: float = 10.0
    maximum_future_skew_s: float = 1.0


def is_fresh(event: Event, clock: datetime, policy: FusionPolicy) -> bool:
    return -policy.maximum_future_skew_s <= age_s(event.observed_at, clock) <= policy.freshness_s


def derive_network(
    event: Event, clock: datetime, policy: FusionPolicy, flow: FlowObservation | None = None
) -> Event | None:
    result = event.payload
    if (
        not isinstance(result, Prediction)
        or not result.is_intrusion
        or result.review_only is not None
        or not is_fresh(event, clock, policy)
    ):
        return None
    explanation = f"{result.model_id} flagged a flow for review."
    if flow is not None:
        fields = flow.features
        explanation += (
            f" {flow.protocol or 'Transport'} port {fields.destination_port}, "
            f"{fields.packets_forward} forward and {fields.packets_backward} return packets "
            f"over {fields.duration_us / 1000:.3f} ms."
        )
    return event.model_copy(
        update={
            "event_id": uuid5(NAMESPACE_URL, f"sentinelfusion:network:{event.event_id}"),
            "payload": Alert(
                category="network",
                severity="warning",
                score=result.score,
                evidence=(event.event_id,),
                explanation=explanation,
                policy="flow-evidence-1",
            ),
        }
    )


def correlate(network: Event, person: Event, clock: datetime, policy: FusionPolicy) -> Event | None:
    result, count = network.payload, person.payload
    if (
        not isinstance(result, Prediction)
        or not isinstance(count, PersonCount)
        or not result.is_intrusion
        or result.review_only is not None
        or result.score < policy.confidence_threshold
        or count.count < policy.count_threshold
        or network.mode != person.mode
        or network.replay_run_id != person.replay_run_id
        or not is_fresh(network, clock, policy)
        or not is_fresh(person, clock, policy)
        or abs(age_s(person.observed_at, network.observed_at)) > policy.window_s
    ):
        return None
    return network.model_copy(
        update={
            "event_id": uuid5(
                NAMESPACE_URL, f"sentinelfusion:temporal-1:{network.event_id}:{person.event_id}"
            ),
            "observed_at": max(network.observed_at, person.observed_at),
            "ingested_at": max(network.ingested_at, person.ingested_at),
            "payload": Alert(
                category="correlated",
                severity="high",
                score=result.score,
                evidence=(network.event_id, person.event_id),
                explanation="A model flag and a qualifying person count occurred close in time.",
                policy="flow-evidence-1",
            ),
        }
    )
