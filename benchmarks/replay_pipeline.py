"""Measure bounded replay, durable alert writes and explicit queue pressure."""

import asyncio
import json
import platform
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sentinelfusion.core.config import Settings
from sentinelfusion.domain import FlowObservation, InterfaceSample, PersonCount
from sentinelfusion.ml.registry import publish
from sentinelfusion.network.features import FlowFeatures
from sentinelfusion.runtime import Runtime

BATCHES = 12
PAIRS_PER_BATCH = 32
CAPACITY = 64
PRESSURE_ATTEMPTS = 96


async def measure(state: Path) -> dict[str, object]:
    settings = Settings(
        _env_file=None,
        state_dir=state,
        network_sensor_enabled=False,
        flow_capture_enabled=False,
        vision_enabled=False,
        event_queue_capacity=CAPACITY,
        network_model_id="benchmark",
        allow_experimental_network_model=True,
    )
    observed = datetime.now(UTC)
    publish(
        state / "models",
        "benchmark",
        {
            "algorithm": "logistic",
            "threshold": 0.65,
            "calibration": (1, 0),
            "release": "experimental",
            "created_at": observed.isoformat(),
            "dataset_sha256": "a" * 64,
            "license": "synthetic benchmark fixture",
        },
        {"mean": [0] * 4, "scale": [1] * 4, "coef": [0] * 4, "intercept": 3},
    )
    flow = FlowObservation(
        protocol="TCP",
        features=FlowFeatures(
            duration_us=125_000,
            packets_forward=1,
            packets_backward=1,
            destination_port=443,
        ),
    )
    count = PersonCount(
        camera_session_id=uuid4(),
        count=5,
        model_id="benchmark",
        model_version="a" * 64,
        inference_ms=0,
    )
    runtime = Runtime(settings)
    await runtime.start()
    try:
        if runtime.model is None:
            raise RuntimeError("Synthetic benchmark model did not load")
        batch_ms = []
        for _ in range(BATCHES):
            started = time.perf_counter()
            for _ in range(PAIRS_PER_BATCH):
                run = uuid4()
                for payload in (flow, count):
                    if not runtime.emit("benchmark", payload, observed, mode="test", run=run):
                        raise RuntimeError("Cannot fit the intended batch in the queue")
            await runtime.queue.join()
            batch_ms.append((time.perf_counter() - started) * 1000)

        alerts = runtime.store.page("test", None, 5000, "alert").events
        if len(alerts) != BATCHES * PAIRS_PER_BATCH * 2 or runtime.dropped:
            raise RuntimeError("Unexpected alert count or event loss")
        sample = InterfaceSample(
            interface="benchmark", interval_s=1, bytes_received=120, bytes_sent=60
        )
        run = uuid4()
        accepted = sum(
            runtime.emit("benchmark", sample, observed, mode="test", run=run)
            for _ in range(PRESSURE_ATTEMPTS)
        )
        await runtime.queue.join()
        if accepted != CAPACITY or runtime.dropped != PRESSURE_ATTEMPTS - CAPACITY:
            raise RuntimeError("Saturated queue drop accounting mismatch")
        return {
            "created_at": observed.isoformat(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "batch_count": BATCHES,
            "inputs_per_batch": PAIRS_PER_BATCH * 2,
            "batch_drain_ms": batch_ms,
            "inputs_per_second": (BATCHES * PAIRS_PER_BATCH * 2 * 1000) / sum(batch_ms),
            "persisted_alerts": len(alerts),
            "pressure_attempts": PRESSURE_ATTEMPTS,
            "pressure_accepted": accepted,
            "pressure_dropped": runtime.dropped,
        }
    finally:
        await runtime.close()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="sentinelfusion-pipeline-") as temporary:
        print(json.dumps(asyncio.run(measure(Path(temporary))), indent=2))
