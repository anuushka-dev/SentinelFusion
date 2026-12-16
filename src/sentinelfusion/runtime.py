import asyncio
import logging
import sqlite3
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sentinelfusion.core.config import Settings
from sentinelfusion.domain import (
    Alert,
    Event,
    EventPayload,
    FlowObservation,
    InterfaceSample,
    Mode,
    PersonCount,
    Prediction,
    SensorStatus,
    ServiceObservation,
    WatchedAppObservation,
)
from sentinelfusion.fusion import FusionPolicy, correlate, derive_network
from sentinelfusion.ml.registry import Model, load_model
from sentinelfusion.network.features import weak_evidence
from sentinelfusion.network.sensor import interface_counters, passive_flows
from sentinelfusion.network.traffic import Traffic, review_reason
from sentinelfusion.network.windows import windows_counters, windows_flows
from sentinelfusion.phone import PhoneAlerts
from sentinelfusion.storage import Store
from sentinelfusion.vision import Detector

logger = logging.getLogger(__name__)


def data_store(settings: Settings) -> Store:
    return Store(
        settings.state_dir / "events.sqlite3", settings.event_retention_days, settings.max_events
    )


@dataclass
class CameraLease:
    owner: str
    id: UUID = field(default_factory=uuid4)
    touched: float = field(default_factory=time.monotonic)


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = data_store(settings)
        self.models = settings.state_dir / "models"
        self.weights: Path = settings.state_dir / "weights"
        self.policy = FusionPolicy(
            settings.person_count_threshold,
            settings.intrusion_confidence_threshold,
            settings.correlation_window_seconds,
            settings.sensor_freshness_seconds,
        )
        self.queue: asyncio.Queue[tuple[Event, Model | None]] = asyncio.Queue(
            settings.event_queue_capacity
        )
        self.session = uuid4()
        self.sequence = 0
        self.dropped = 0
        self.storage_ok = True
        self.detector: Detector | None = None
        self.model: Model | None = None
        self.camera: CameraLease | None = None
        self.vision_lock = asyncio.Lock()
        self.session_lock = asyncio.Lock()
        self.health: dict[str, SensorStatus] = {}
        self.update_at: dict[str, float] = {}
        self.tasks: list[asyncio.Task[None]] = []
        self.windows_tasks: list[asyncio.Task[None]] = []
        self.windows_interface = ""
        self.traffic = Traffic()
        self.phone = PhoneAlerts(settings.state_dir)
        self.windows_flows = False
        self.windows_owner: str | None = None
        self.worker: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self.worker = asyncio.create_task(self._work())
        self.tasks.append(asyncio.create_task(self._maintain_retention()))
        if self.settings.network_sensor_enabled:
            self.tasks.append(
                self._launch(
                    "network", interface_counters(self.settings.network_interface, self.emit)
                )
            )
        if self.settings.flow_capture_enabled:
            self.tasks.append(
                self._launch("flows", passive_flows(self.settings.network_interface, self.emit))
            )
        if self.settings.windows_interface:
            await self.set_windows_monitor(
                self.settings.windows_interface, self.settings.windows_flows_enabled
            )
        if self.settings.network_model_id:
            try:
                await self.select_model(self.settings.network_model_id)
            except ValueError, RuntimeError, OSError, KeyError, TypeError:
                logger.warning("Selected network model unavailable")
        if self.settings.vision_enabled:
            try:
                self.detector = await asyncio.to_thread(
                    Detector,
                    self.weights,
                    self.settings.vision_model_id,
                    self.settings.vision_device,
                    self.settings.vision_threshold,
                )
            except ValueError, RuntimeError, OSError, ImportError, KeyError, TypeError:
                logger.warning("Selected vision model unavailable")

    def _launch(
        self, component: Literal["network", "flows", "windows"], job: Coroutine[Any, Any, None]
    ) -> asyncio.Task[None]:
        async def supervise() -> None:
            try:
                await job
            except Exception:
                logger.exception("Local sensor stopped")
                self.emit(
                    "runtime",
                    SensorStatus(component=component, state="unavailable", reason="worker_stopped"),
                    datetime.now(UTC),
                )

        return asyncio.create_task(supervise())

    async def set_windows_monitor(
        self, interface: str, flows: bool = False, owner: str | None = None
    ) -> None:
        for task in self.windows_tasks:
            task.cancel()
        await asyncio.gather(*self.windows_tasks, return_exceptions=True)
        self.windows_tasks.clear()
        self.health.pop("windows", None)
        if self.windows_flows:
            self.health.pop("flows", None)
        self.windows_interface, self.windows_flows, self.windows_owner = interface, flows, owner
        self.traffic = Traffic()
        if interface:
            self.windows_tasks.append(
                asyncio.create_task(
                    self.traffic.observe_host(
                        interface, self._review_port, self._review_watched_app
                    )
                )
            )
            self.windows_tasks.append(
                self._launch("windows", windows_counters(interface, self.emit))
            )
            if flows:
                self.windows_tasks.append(
                    self._launch("flows", windows_flows(interface, self.emit, self.traffic))
                )

    def _review_port(self, port: int) -> None:
        if port == 21 or port == 23:
            self.emit(
                "windows-connections",
                ServiceObservation.model_validate({"remote_port": port}),
                datetime.now(UTC),
            )

    def _review_watched_app(self) -> None:
        self.emit("windows-connections", WatchedAppObservation(), datetime.now(UTC))

    async def simulate_service_alert(self) -> Event:
        run = uuid4()
        now = datetime.now(UTC)
        example = Event(
            event_id=uuid4(),
            source_id="alert-simulator",
            source_session_id=run,
            source_seq=1,
            mode="test",
            replay_run_id=run,
            observed_at=now,
            ingested_at=now,
            payload=ServiceObservation(remote_port=23),
        )
        alerts = await asyncio.to_thread(self._process, example, None, None)
        return alerts[0]

    async def close(self) -> None:
        await self.set_windows_monitor("")
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.queue.join()
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        self.store.close()
        if self.phone.delivery:
            await self.phone.delivery

    async def _maintain_retention(self) -> None:
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(self.store.prune)
                async with self.session_lock:
                    if self.windows_owner and not await asyncio.to_thread(
                        self.store.allows, self.windows_owner, "operator"
                    ):
                        await self.set_windows_monitor("")
            except sqlite3.Error:
                self.storage_ok = False
                logger.warning("Event retention maintenance failed")

    async def select_model(self, model_id: str) -> Model:
        candidate = await asyncio.to_thread(
            load_model,
            self.models,
            model_id,
            self.settings.allow_experimental_network_model,
        )
        self.model = candidate
        return candidate

    def emit(
        self,
        source: str,
        payload: EventPayload,
        observed: datetime,
        *,
        mode: Mode = "live",
        run: UUID | None = None,
        key: UUID | None = None,
        model_override: Model | None = None,
    ) -> bool:
        self.sequence += 1
        try:
            event = Event(
                source_id=source,
                event_id=key or uuid4(),
                source_session_id=self.session,
                source_seq=self.sequence,
                mode=mode,
                replay_run_id=run,
                observed_at=observed,
                ingested_at=datetime.now(UTC),
                payload=payload,
            )
            self.queue.put_nowait((event, model_override))
        except asyncio.QueueFull:
            self.dropped += 1
            return False
        if mode == "live":
            if (
                isinstance(payload, InterfaceSample)
                and source == "windows-sensor"
                and payload.interface == self.windows_interface
            ):
                self.traffic.received += payload.bytes_received
                self.traffic.sent += payload.bytes_sent
            if isinstance(payload, SensorStatus):
                self.health[payload.component] = payload
                self.update_at[payload.component] = time.monotonic()
            elif source in ("wsl-counter", "windows-sensor"):
                component = "windows" if source == "windows-sensor" else "network"
                self.update_at[component] = time.monotonic()
        return True

    async def _work(self) -> None:
        while True:
            event, model_override = await self.queue.get()
            try:
                alerts = await asyncio.to_thread(
                    self._process, event, model_override or self.model, self.current_camera_id()
                )
                if event.mode == "live" and alerts:
                    self.phone.dispatch()
                self.storage_ok = True
            except sqlite3.Error, OSError:
                self.storage_ok = False
                logger.exception("Persistence failed")
            except Exception:
                self.dropped += 1
                logger.exception("An event could not be processed")
            finally:
                self.queue.task_done()

    def current_camera_id(self) -> UUID | None:
        active = self.camera
        if active and time.monotonic() - active.touched <= self.policy.freshness_s:
            return active.id
        return None

    def _process(self, event: Event, model: Model | None, camera_id: UUID | None) -> list[Event]:
        if self.store.contains(event.event_id):
            return []
        clock = datetime.now(UTC) if event.mode == "live" else event.observed_at
        events = [event]
        if isinstance(event.payload, WatchedAppObservation):
            events.append(
                event.model_copy(
                    update={
                        "event_id": uuid5(event.event_id, "app-review"),
                        "payload": Alert(
                            category="app_review",
                            severity="warning",
                            score=None,
                            evidence=(event.event_id,),
                            policy="app-review-1",
                            explanation="An app you marked for review has an established TCP connection. Check the live connection table.",
                        ),
                    }
                )
            )
        if isinstance(event.payload, ServiceObservation):
            explanation = review_reason(event.payload.remote_port)
            if explanation:
                events.append(
                    event.model_copy(
                        update={
                            "event_id": uuid5(event.event_id, "service-review"),
                            "payload": Alert(
                                category="service_review",
                                severity="warning",
                                score=None,
                                evidence=(event.event_id,),
                                explanation=explanation,
                                policy="service-review-1",
                            ),
                        }
                    )
                )
        prediction: Event | None = None
        if isinstance(event.payload, FlowObservation) and model:
            start = time.perf_counter()
            try:
                score = model.score(event.payload.features.vector())
            except ValueError, RuntimeError:
                logger.warning("Network inference rejected a flow")
                self.store.append(events)
                return []
            features = event.payload.features
            limited: Literal["single_packet", "zero_duration"] | None = None
            if weak_evidence(features):
                limited = (
                    "single_packet"
                    if features.packets_forward + features.packets_backward == 1
                    else "zero_duration"
                )
            prediction = event.model_copy(
                update={
                    "event_id": uuid5(
                        NAMESPACE_URL,
                        f"sentinelfusion:prediction:{event.event_id}:{model.manifest.sha256}",
                    ),
                    "payload": Prediction(
                        flow_id=event.event_id,
                        score=score,
                        threshold=model.manifest.threshold,
                        is_intrusion=score >= model.manifest.threshold,
                        review_only=limited,
                        model_id=model.manifest.model_id,
                        model_version=model.manifest.sha256,
                        inference_ms=(time.perf_counter() - start) * 1000,
                        experimental=model.manifest.release == "experimental",
                    ),
                }
            )
            events.append(prediction)
            independent = derive_network(prediction, clock, self.policy, event.payload)
            if independent:
                events.append(independent)
        matches = []
        if prediction:
            for person in self.store.recent("person_count", event.mode, event.replay_run_id):
                count = person.payload
                if event.mode == "live" and (
                    not isinstance(count, PersonCount) or count.camera_session_id != camera_id
                ):
                    continue
                alert = correlate(prediction, person, clock, self.policy)
                if alert:
                    matches.append(
                        (
                            abs((prediction.observed_at - person.observed_at).total_seconds()),
                            str(person.event_id),
                            alert,
                        )
                    )
        elif isinstance(event.payload, PersonCount) and (
            event.mode != "live" or event.payload.camera_session_id == camera_id
        ):
            for network in self.store.recent(
                "intrusion_prediction", event.mode, event.replay_run_id
            ):
                alert = correlate(network, event, clock, self.policy)
                if alert:
                    matches.append(
                        (
                            abs((event.observed_at - network.observed_at).total_seconds()),
                            str(network.event_id),
                            alert,
                        )
                    )
        if matches:
            events.append(min(matches, key=lambda match: match[:2])[2])
        return self.store.append(events, cooldown_s=self.settings.alert_cooldown_seconds)

    def component(self, name: str, enabled: bool) -> str:
        if not enabled:
            return "disabled"
        status = self.health.get(name)
        if status is None:
            return "unavailable"
        if (
            status.state == "ready"
            and name in ("network", "windows")
            and (time.monotonic() - self.update_at.get(name, 0) > self.policy.freshness_s)
        ):
            return "stale"
        return status.state
