import json
import runpy
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

EVALUATOR = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/evaluate-alert-policy.py")
)


def test_alert_metrics_keep_deferred_positives_in_denominator():
    features = np.array(
        [[0, 1, 0, 443], [0, 1, 1, 443], [1, 2, 0, 443], [5, 1, 1, 443]], dtype=np.uint64
    )
    weak = EVALUATOR["weak_mask"](features)
    assert weak.tolist() == [True, True, False, False]
    result = EVALUATOR["split_report"](
        np.array([1, 0, 1, 0], dtype=np.uint16),
        ["BENIGN", "sample"],
        np.array([True, True, True, False]),
        weak,
    )
    assert result["rows"] == 4 and result["coverage"] == 0.5
    assert result["weak_positive"] == 1
    assert result["baseline"]["recall"] == 1.0
    assert result["baseline"]["false_positive_rate"] == 0.5
    assert result["eligible"] == {
        "tn": 2,
        "fp": 0,
        "fn": 1,
        "tp": 1,
        "precision": 1.0,
        "recall": 0.5,
        "false_positive_rate": 0.0,
    }
    assert result["affected_families"] == [
        {"family": "sample", "support": 2, "baseline_tp": 2, "eligible_tp": 1}
    ]


def test_offline_evaluator_rejects_unknown_projection(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "prepared.npz").write_bytes(b"unapproved")
    with pytest.raises(ValueError, match="audited grouped projection"):
        EVALUATOR["evaluate"](tmp_path)


def test_windows_report_filters_mode_source_and_limit_without_labelling(tmp_path):
    path = tmp_path / "events.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TABLE events (cursor INTEGER PRIMARY KEY, mode TEXT, kind TEXT, body TEXT)"
        )
        for mode, source, duration in [
            ("live", "windows-flow", 9),
            ("live", "windows-flow", 0),
            ("live", "wsl-flow", 5),
            ("replay", "windows-flow", 5),
            ("test", "windows-flow", 5),
        ]:
            features = {
                "duration_us": duration,
                "packets_forward": 1,
                "packets_backward": 1,
                "destination_port": 443,
            }
            body = json.dumps({"source_id": source, "payload": {"features": features}})
            db.execute("INSERT INTO events VALUES (NULL, ?, 'flow_observation', ?)", (mode, body))
        db.commit()
    model = SimpleNamespace(
        manifest=SimpleNamespace(threshold=0.5), predict=lambda rows: np.full(len(rows), 0.5)
    )
    result = EVALUATOR["windows_counts"](path, 1, {"fixture": model})
    assert result == {
        "rows": 1,
        "weak": 1,
        "models": {"fixture": {"baseline_flags": 1, "eligible_flags": 0, "deferred_flags": 1}},
    }
    assert EVALUATOR["windows_counts"](path, 20, {"fixture": model})["rows"] == 2
