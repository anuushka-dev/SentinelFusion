"""Compare frozen model flags and automated alert eligibility without changing runtime state.

An eligible hit is a model flag with sufficient packet evidence, before freshness and
cooldown. Each confusion matrix uses the entire split. A deferred positive therefore
counts as a missed automatic alert. Retained Windows observations have no truth labels.
"""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from sentinelfusion.ml.registry import Model, load_model
from sentinelfusion.ml.replay import MAX_COMPRESSED_BYTES
from sentinelfusion.network.features import (
    FEATURE_NAMES,
    FEATURE_VERSION,
    FlowFeatures,
    weak_evidence,
)

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("xgboost", "torch-mlp", "local-forest", "logistic")
type Mask = NDArray[np.bool_]
type Rows = NDArray[np.uint64]
type Summary = dict[str, Any]


def counts(positive: Mask, flags: Mask) -> Summary:
    tp = int(np.count_nonzero(flags & positive))
    fp = int(np.count_nonzero(flags & ~positive))
    fn = int(positive.sum()) - tp
    tn = len(positive) - int(positive.sum()) - fp
    return {
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "tp": tp,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "false_positive_rate": fp / (tn + fp) if tn + fp else None,
    }


def decisions(model: Model, features: Rows) -> Mask:
    scores = np.asarray(model.predict(features))
    if scores.shape != (len(features),) or not np.isfinite(scores).all():
        raise ValueError("Invalid model output")
    return np.asarray(scores >= model.manifest.threshold, dtype=np.bool_)


def weak_mask(features: Rows) -> Mask:
    return np.fromiter(
        (
            weak_evidence(FlowFeatures(**dict(zip(FEATURE_NAMES, map(int, row), strict=True))))
            for row in features
        ),
        dtype=np.bool_,
        count=len(features),
    )


def split_report(family: NDArray[np.uint16], labels: list[str], flags: Mask, weak: Mask) -> Summary:
    positive = family > 0
    eligible = flags & ~weak
    affected = []
    for code in np.unique(family[positive & flags & weak]):
        group = family == code
        affected.append(
            {
                "family": labels[int(code)],
                "support": int(group.sum()),
                "baseline_tp": int((flags & group).sum()),
                "eligible_tp": int((eligible & group).sum()),
            }
        )
    return {
        "rows": len(family),
        "benign": int((~positive).sum()),
        "positive": int(positive.sum()),
        "weak": int(weak.sum()),
        "weak_positive": int((weak & positive).sum()),
        "coverage": float((~weak).mean()),
        "baseline": counts(positive, flags),
        "eligible": counts(positive, eligible),
        "affected_families": affected,
    }


def windows_counts(path: Path, limit: int, models: dict[str, Model]) -> Summary:
    """Use only the four derived features. Export aggregate match counts and no event details."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        records = db.execute(
            """SELECT json_extract(body, '$.payload.features') FROM events
               WHERE mode='live' AND kind='flow_observation'
               AND json_extract(body, '$.source_id')='windows-flow'
               ORDER BY cursor DESC LIMIT ?""",
            (limit,),
        )
        rows = [FlowFeatures.model_validate_json(body).vector() for (body,) in records]
    if not rows:
        return {"rows": 0}
    features = np.asarray(rows, dtype=np.uint64)
    weak = weak_mask(features)
    comparison = {}
    for name, model in models.items():
        flags = decisions(model, features)
        comparison[name] = {
            "baseline_flags": int(flags.sum()),
            "eligible_flags": int((flags & ~weak).sum()),
            "deferred_flags": int((flags & weak).sum()),
        }
    return {"rows": len(features), "weak": int(weak.sum()), "models": comparison}


def evaluate(state: Path, live_limit: int = 0) -> Summary:
    source = json.loads((ROOT / "data/manifests/cic-ids2017.json").read_text(encoding="utf-8"))
    expected = source["prepared_sha256"]
    with (state / "data/prepared.npz").open("rb") as stream:
        encoded = stream.read(MAX_COMPRESSED_BYTES + 1)
    if len(encoded) > MAX_COMPRESSED_BYTES or hashlib.sha256(encoded).hexdigest() != expected:
        raise ValueError("Expected the audited grouped projection")
    manifest = json.loads((state / "data/manifest.json").read_text(encoding="utf-8"))
    if manifest["prepared_sha256"] != expected or manifest["feature_version"] != FEATURE_VERSION:
        raise ValueError("Incompatible prepared dataset metadata")
    models = {name: load_model(state / "models", name, allow_experimental=True) for name in MODELS}
    summaries: dict[str, Summary] = {}
    for name, model in models.items():
        if model.manifest.dataset_sha256 != expected:
            raise ValueError(f"Model {name} was trained on a different projection")
        summaries[name] = {"sha256": model.manifest.sha256, "threshold": model.manifest.threshold}
    with np.load(BytesIO(encoded), allow_pickle=False) as data:
        features, family, split = data["features"], data["family"], data["split"]
    for split_id, split_name in ((1, "validation"), (2, "test")):
        selected = split == split_id
        rows, truth = features[selected], family[selected]
        weak = weak_mask(rows)
        for name, model in models.items():
            summaries[name][split_name] = split_report(
                truth, manifest["labels"], decisions(model, rows), weak
            )
    report = {"version": 1, "dataset_sha256": expected, "models": summaries}
    if live_limit:
        report["unlabelled_windows"] = windows_counts(state / "events.sqlite3", live_limit, models)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state-dir", type=Path, default=Path.home() / ".local/state/sentinelfusion"
    )
    parser.add_argument(
        "--live-limit",
        type=int,
        default=0,
        help="Include counts from the most recent 1–5000 Windows flows (default off)",
    )
    parser.add_argument("--output", type=Path, help="Create a new report instead of printing JSON")
    args = parser.parse_args()
    if not 0 <= args.live_limit <= 5000:
        parser.error("--live-limit must be between 0 and 5000")
    if args.output and args.output.exists():
        parser.error("The output path already exists. Choose a new file.")
    content = json.dumps(evaluate(args.state_dir, args.live_limit), allow_nan=False, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf-8") as target:
            target.write(content + "\n")
    else:
        print(content)


if __name__ == "__main__":
    main()
