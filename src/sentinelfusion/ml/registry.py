import hashlib
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from sentinelfusion.core.files import digest, write_json
from sentinelfusion.network.features import FEATURE_NAMES, FEATURE_VERSION

MODEL_ID = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
WIDTH = len(FEATURE_NAMES)


class ModelManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    model_id: str
    feature_version: Literal["bidirectional-flow-1"]
    features: tuple[str, ...]
    algorithm: Literal["logistic", "xgboost", "torch-mlp", "local-forest"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    threshold: float = Field(gt=0, lt=1)
    calibration: tuple[float, float]
    release: Literal["validated", "experimental"]
    created_at: str
    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    license: str


class Model:
    def __init__(self, manifest: ModelManifest, raw: dict[str, Any]) -> None:
        self.manifest = manifest
        self.mean = np.asarray(raw["mean"], dtype=np.float64)
        self.scale = np.asarray(raw["scale"], dtype=np.float64)
        if self.mean.shape != (WIDTH,) or self.scale.shape != (WIDTH,):
            raise ValueError("Model scaling does not match the feature contract")
        if (
            not np.isfinite(self.mean).all()
            or not np.isfinite(self.scale).all()
            or (self.scale <= 0).any()
        ):
            raise ValueError("Model scaling contains invalid values")
        self.raw = raw
        self.booster: Any = None
        if manifest.algorithm in ("xgboost", "local-forest"):
            from xgboost import Booster

            self.booster = Booster(params={"nthread": 2})
            self.booster.load_model(bytearray(json.dumps(raw["booster"]).encode()))
            if self.booster.num_features() != WIDTH:
                raise ValueError("XGBoost feature width mismatch")
        # Probe the shape and finite output before making the model available.
        probe = self.predict(np.zeros((1, WIDTH)))
        if probe.shape != (1,) or not np.isfinite(probe).all():
            raise ValueError("Invalid model output")

    def predict(self, rows: Any) -> Any:
        x = (np.log1p(np.asarray(rows, dtype=np.float64)) - self.mean) / self.scale
        if self.manifest.algorithm == "logistic":
            margin = x @ np.asarray(self.raw["coef"]) + self.raw["intercept"]
        elif self.manifest.algorithm in ("xgboost", "local-forest"):
            margin = self.booster.inplace_predict(x.astype(np.float32), predict_type="margin")
        else:
            hidden = np.maximum(0, x @ np.asarray(self.raw["w1"]).T + self.raw["b1"])
            margin = hidden @ np.asarray(self.raw["w2"]) + self.raw["b2"]
        slope, intercept = self.manifest.calibration
        return 1.0 / (1.0 + np.exp(-np.clip(slope * margin + intercept, -60, 60)))

    def score(self, features: Sequence[int]) -> float:
        result = float(self.predict([features])[0])
        if not math.isfinite(result):
            raise ValueError("Model produced a non-finite probability")
        return result


def load_model(root: Path, model_id: str, allow_experimental: bool = False) -> Model:
    if not MODEL_ID.fullmatch(model_id):
        raise ValueError("Invalid model ID")
    resolved_root = root.resolve()
    path = (root / model_id / "manifest.json").resolve()
    if not path.is_relative_to(resolved_root) or path.stat().st_size > 64_000:
        raise ValueError("Invalid model manifest path or size")
    manifest = ModelManifest.model_validate_json(path.read_bytes())
    if manifest.model_id != model_id or manifest.features != FEATURE_NAMES:
        raise ValueError("Model identity or feature contract mismatch")
    if manifest.release == "experimental" and not allow_experimental:
        raise ValueError("Experimental model requires explicit opt-in")
    artifact = (path.parent / f"{manifest.sha256}.json").resolve()
    if not artifact.is_relative_to(resolved_root) or artifact.stat().st_size > 8_000_000:
        raise ValueError("Invalid artifact path or size")
    if digest(artifact) != manifest.sha256:
        raise ValueError("Model digest mismatch")
    return Model(manifest, json.loads(artifact.read_text(encoding="utf-8")))


def list_models(root: Path) -> list[ModelManifest]:
    if not root.is_dir():
        return []
    results = []
    for path in sorted(root.iterdir())[:128]:
        manifest = path / "manifest.json"
        if MODEL_ID.fullmatch(path.name) and manifest.is_file():
            try:
                if (
                    manifest.resolve().is_relative_to(root.resolve())
                    and manifest.stat().st_size <= 64_000
                ):
                    item = ModelManifest.model_validate_json(manifest.read_bytes())
                    if item.model_id == path.name and item.features == FEATURE_NAMES:
                        results.append(item)
            except OSError, ValueError:
                continue
    return results


def publish(root: Path, model_id: str, metadata: dict[str, Any], document: dict[str, Any]) -> None:
    if not MODEL_ID.fullmatch(model_id):
        raise ValueError("Invalid model ID")
    directory = root / model_id
    directory.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(document, indent=2, allow_nan=False).encode() + b"\n"
    sha = hashlib.sha256(encoded).hexdigest()
    manifest = ModelManifest(
        model_id=model_id,
        feature_version=FEATURE_VERSION,
        features=FEATURE_NAMES,
        sha256=sha,
        **metadata,
    )
    Model(manifest, document)
    write_json(directory / f"{sha}.json", document)
    write_json(directory / "manifest.json", manifest.model_dump(mode="json"))
