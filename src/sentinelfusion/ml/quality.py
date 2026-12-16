"""Read a bounded local evaluation only for the model version that was measured."""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from sentinelfusion.ml.registry import ModelManifest


class EvaluationCounts(BaseModel):
    model_config = ConfigDict(strict=True)
    tn: int = Field(ge=0)
    fp: int = Field(ge=0)
    fn: int = Field(ge=0)
    tp: int = Field(ge=0)


def evaluation_counts(state: Path, manifests: list[ModelManifest]) -> dict[str, EvaluationCounts]:
    path = state / "reports/alert-policy-v1.json"
    try:
        with path.open("rb") as source:
            raw = source.read(64_001)
        if len(raw) > 64_000:
            return {}
        report = json.loads(raw)
        if report["version"] != 1 or not isinstance(report["models"], dict):
            return {}
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        return {}
    result: dict[str, EvaluationCounts] = {}
    for manifest in manifests:
        try:
            row = report["models"][manifest.model_id]
            if (
                manifest.dataset_sha256 != report["dataset_sha256"]
                or manifest.sha256 != row["sha256"]
                or manifest.threshold != row["threshold"]
            ):
                continue
            test = row["test"]
            counts = EvaluationCounts.model_validate(test["eligible"])
            if (
                counts.tn + counts.fp == test["benign"] > 0
                and counts.tp + counts.fn == test["positive"] > 0
                and test["benign"] + test["positive"] == test["rows"]
            ):
                result[manifest.model_id] = counts
        except ValueError, TypeError, KeyError:
            continue
    return result
