import numpy as np
import pytest

from sentinelfusion.ml.dataset import group_hash, unique_groups
from sentinelfusion.ml.registry import load_model, publish


def test_feature_vector_deduplication_prevents_split_overlap():
    keys = np.array(
        [[10, 1, 0, 80], [10, 1, 0, 80], [41, 2, 1, 443], [41, 2, 1, 443]], dtype=np.uint64
    )
    groups, labels, conflicts, duplicates = unique_groups(keys, np.array([0, 0, 0, 1]))
    assert groups.tolist() == [[10, 1, 0, 80]]
    assert labels.tolist() == [0] and conflicts == 2 and duplicates == 2
    assert group_hash(groups, 42).tolist() == group_hash(keys[:1], 42).tolist()


def test_registry_checks_model_integrity_contract_and_policy(tmp_path):
    meta = {
        "algorithm": "logistic",
        "threshold": 0.65,
        "calibration": (1, 0),
        "release": "experimental",
        "created_at": "2026-01-01T00:00:00Z",
        "dataset_sha256": "b" * 64,
        "license": "test fixture",
    }
    publish(
        tmp_path,
        "fixture",
        meta,
        {
            "mean": [0] * 4,
            "scale": [1] * 4,
            "coef": [0] * 4,
            "intercept": 0,
        },
    )
    with pytest.raises(ValueError, match="explicit opt-in"):
        load_model(tmp_path, "fixture")
    model = load_model(tmp_path, "fixture", allow_experimental=True)
    assert model.score([10, 1, 0, 80]) == 0.5
    artifact = tmp_path / "fixture" / f"{model.manifest.sha256}.json"
    artifact.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        load_model(tmp_path, "fixture", allow_experimental=True)
