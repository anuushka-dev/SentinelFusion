import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import psutil
from PIL import Image

from sentinelfusion.core.config import Settings
from sentinelfusion.core.files import write_json
from sentinelfusion.domain import Event, PersonCount, Prediction
from sentinelfusion.fusion import FusionPolicy, correlate
from sentinelfusion.ml.registry import load_model
from sentinelfusion.vision import WEIGHTS_SHA256, Detector


def benchmark(settings: Settings, runs: int, *, vision: bool, http: bool) -> dict[str, Any]:
    if not 3 <= runs <= 200:
        raise ValueError("Benchmark runs must be between 3 and 200")
    results: dict[str, Any] = {
        "host": platform.platform(),
        "python": platform.python_version(),
        "runs": runs,
        "created_at": datetime.now(UTC).isoformat(),
    }

    def summary(samples: list[float]) -> dict[str, float | list[float]]:
        ordered = sorted(samples)
        return {
            "samples_ms": samples,
            "p50_ms": statistics.median(samples),
            "p95_ms": ordered[int((len(samples) - 1) * 0.95)],
            "p99_ms": ordered[int((len(samples) - 1) * 0.99)],
        }

    timestamp = datetime.now(UTC)
    event_base = {
        "source_id": "benchmark",
        "source_session_id": uuid4(),
        "source_seq": 0,
        "mode": "test",
        "replay_run_id": uuid4(),
        "observed_at": timestamp,
        "ingested_at": timestamp,
    }
    prediction = Event.model_validate(
        {
            **event_base,
            "event_id": uuid4(),
            "payload": Prediction(
                flow_id=uuid4(),
                model_id="benchmark",
                model_version=WEIGHTS_SHA256,
                score=0.9,
                threshold=0.8,
                is_intrusion=True,
                inference_ms=0.0,
                experimental=True,
            ),
        }
    )
    people = Event.model_validate(
        {
            **event_base,
            "event_id": uuid4(),
            "payload": PersonCount(
                camera_session_id=uuid4(),
                count=5,
                model_id="benchmark",
                model_version=WEIGHTS_SHA256,
                inference_ms=0.0,
            ),
        }
    )
    measurements = []
    policy = FusionPolicy()
    for _ in range(runs):
        start = time.perf_counter()
        assert correlate(prediction, people, timestamp, policy) is not None
        measurements.append((time.perf_counter() - start) * 1000)
    results["fusion_fixture"] = summary(measurements)

    if settings.network_model_id:
        model = load_model(
            settings.state_dir / "models",
            settings.network_model_id,
            settings.allow_experimental_network_model,
        )
        model.score((1000, 4, 4, 443))
        measurements = []
        for _ in range(runs):
            start = time.perf_counter()
            model.score((1000, 4, 4, 443))
            measurements.append((time.perf_counter() - start) * 1000)
        results["network_fixture"] = {"model": model.manifest.model_id, **summary(measurements)}

    if vision:
        detector = Detector(
            settings.state_dir / "weights",
            settings.vision_model_id,
            settings.vision_device,
            settings.vision_threshold,
        )
        image = Image.new("RGB", (320, 320), (30, 33, 34))
        for _ in range(3):
            detector.detect(image.copy())
        measurements = []
        for _ in range(runs):
            start = time.perf_counter()
            detector.detect(image.copy())
            measurements.append((time.perf_counter() - start) * 1000)
        vision_summary: dict[str, Any] = {
            "device": detector.device,
            "model": detector.model_id,
            "workload": "blank 320x320 synthetic RGB; three warmups",
            **summary(measurements),
            "frames_per_second": 1000 / statistics.mean(measurements),
        }
        if detector.device == "cuda":
            import torch

            vision_summary["peak_allocated_mib"] = torch.cuda.max_memory_allocated() / 1024**2
            vision_summary["peak_reserved_mib"] = torch.cuda.max_memory_reserved() / 1024**2
        results["vision_fixture"] = vision_summary

    if http:
        measurements = []
        opener = build_opener(ProxyHandler({}))
        for _ in range(runs):
            start = time.perf_counter()
            try:
                with opener.open(
                    f"http://127.0.0.1:{settings.app_port}/api/v1/health", timeout=2
                ) as reply:
                    reply.read(128)
            except URLError as error:
                raise ValueError(
                    "Start the local health endpoint before HTTP benchmarking"
                ) from error
            measurements.append((time.perf_counter() - start) * 1000)
        results["http_sequential"] = summary(measurements)
    results["process_rss_mib"] = psutil.Process().memory_info().rss / 1024**2
    return results


def write_benchmark(
    settings: Settings, path: Path, runs: int, vision: bool, http: bool
) -> dict[str, Any]:
    result = benchmark(settings, runs, vision=vision, http=http)
    write_json(path, result)
    return result
