import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, confusion_matrix, f1_score
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRFClassifier

from sentinelfusion.core.files import write_json
from sentinelfusion.ml.dataset import validate_prepared
from sentinelfusion.ml.registry import publish


def sigmoid(score: Any) -> Any:
    return 1 / (1 + np.exp(-np.clip(score, -60, 60)))


def metrics(labels: Any, scores: Any, threshold: float) -> dict[str, Any]:
    predictions = scores >= threshold
    tn, fp, fn, tp = (int(n) for n in confusion_matrix(labels, predictions, labels=[0, 1]).ravel())
    return {
        "macro_f1": float(f1_score(labels, predictions, average="macro", zero_division=0)),
        "precision": tp / max(tp + fp, 1),
        "recall": tp / max(tp + fn, 1),
        "false_positive_rate": fp / max(tn + fp, 1),
        "average_precision": float(average_precision_score(labels, scores)),
        "brier_score": float(brier_score_loss(labels, scores)),
        "confusion_matrix": [[tn, fp], [fn, tp]],
    }


def compact_model(x_train: Any, y_train: Any, x: Any) -> tuple[Any, dict[str, Any]]:
    import torch
    from torch import nn

    torch.manual_seed(42)
    torch.set_num_threads(2)
    input_layer = nn.Linear(x_train.shape[1], 16)
    output_layer = nn.Linear(16, 1)
    network = nn.Sequential(input_layer, nn.ReLU(), output_layer)
    optimizer = torch.optim.AdamW(network.parameters(), lr=0.005)
    torch_x = torch.as_tensor(x_train, dtype=torch.float32)
    torch_y = torch.as_tensor(y_train, dtype=torch.float32)
    loss = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((y_train == 0).sum() / y_train.sum()))
    for _ in range(8):
        permutation = torch.randperm(len(torch_y))
        for offset in range(0, len(torch_y), 512):
            indexes = permutation[offset : offset + 512]
            optimizer.zero_grad()
            loss(network(torch_x[indexes]).flatten(), torch_y[indexes]).backward()
            optimizer.step()
    with torch.no_grad():
        margins = network(torch.as_tensor(x, dtype=torch.float32)).flatten().cpu().numpy()
    return margins, {
        "w1": input_layer.weight.detach().tolist(),
        "b1": input_layer.bias.detach().tolist(),
        "w2": output_layer.weight.detach().flatten().tolist(),
        "b2": float(output_layer.bias.detach().item()),
    }


def train(data: Path, models: Path, report: Path, include_torch: bool = True) -> dict[str, Any]:
    dataset = validate_prepared(data)
    with np.load(data / "prepared.npz", allow_pickle=False) as source:
        x = np.log1p(source["features"].astype(np.float64))
        family, split = source["family"], source["split"]
    y = (family > 0).astype(np.uint8)
    train_rows = split == 0
    valid_rows = np.flatnonzero(split == 1)
    calibrated_rows, choose_rows = valid_rows[::2], valid_rows[1::2]
    test_rows = split == 2
    scale = StandardScaler().fit(x[train_rows])
    x = scale.transform(x)
    train_x, train_y = x[train_rows], y[train_rows]

    baseline = LogisticRegression(max_iter=300, class_weight="balanced", random_state=42)
    baseline.fit(train_x, train_y)
    tree = XGBClassifier(
        n_estimators=90,
        max_depth=5,
        learning_rate=0.12,
        n_jobs=3,
        tree_method="hist",
        random_state=42,
        scale_pos_weight=float((train_y == 0).sum() / train_y.sum()),
    )
    tree.fit(train_x.astype(np.float32), train_y)
    forest = XGBRFClassifier(
        n_estimators=72,
        max_depth=9,
        subsample=0.85,
        colsample_bynode=0.8,
        tree_method="hist",
        n_jobs=3,
        random_state=42,
        scale_pos_weight=float((train_y == 0).sum() / train_y.sum()),
    )
    forest.fit(train_x.astype(np.float32), train_y)
    candidates = [
        (
            "logistic",
            baseline.decision_function(x),
            {
                "coef": baseline.coef_[0].tolist(),
                "intercept": float(baseline.intercept_[0]),
            },
        ),
        (
            "xgboost",
            tree.predict(x.astype(np.float32), output_margin=True),
            {
                "booster": json.loads(tree.get_booster().save_raw(raw_format="json")),
            },
        ),
    ]
    candidates.append(
        (
            "local-forest",
            forest.predict(x.astype(np.float32), output_margin=True),
            {"booster": json.loads(forest.get_booster().save_raw(raw_format="json"))},
        )
    )
    if include_torch:
        margins, network = compact_model(train_x, train_y, x)
        candidates.append(("torch-mlp", margins, network))

    # Freeze comparison and operating points using validation only before looking at test metrics.
    selected: list[tuple[str, dict[str, Any], Any, float, tuple[float, float], dict[str, Any]]] = []
    for model_id, margins, document in candidates:
        margins = np.asarray(margins)
        calibration = LogisticRegression(max_iter=300).fit(
            margins[calibrated_rows].reshape(-1, 1), y[calibrated_rows]
        )
        coefficients = float(calibration.coef_[0, 0]), float(calibration.intercept_[0])
        scores = sigmoid(coefficients[0] * margins + coefficients[1])
        trials = [
            (float(threshold), metrics(y[choose_rows], scores[choose_rows], float(threshold)))
            for threshold in np.linspace(0.05, 0.99, 48)
        ]
        threshold, validation = max(
            trials,
            key=lambda trial: (
                trial[1]["false_positive_rate"] <= 0.02,
                trial[1]["macro_f1"],
                -trial[1]["false_positive_rate"],
            ),
        )
        selected.append((model_id, document, scores, threshold, coefficients, validation))
    best = max(
        selected,
        key=lambda candidate: (
            candidate[5]["false_positive_rate"] <= 0.02,
            candidate[5]["macro_f1"],
        ),
    )[0]

    results: dict[str, Any] = {}
    for model_id, document, scores, threshold, coefficients, validation in selected:
        test = metrics(y[test_rows], scores[test_rows], threshold)
        accepted = (
            model_id == best
            and validation["false_positive_rate"] <= 0.02
            and test["false_positive_rate"] <= 0.02
            and test["recall"] >= 0.65
            and test["precision"] >= 0.70
        )
        release = "validated" if accepted else "experimental"
        document.update(mean=scale.mean_.tolist(), scale=scale.scale_.tolist())
        publish(
            models,
            model_id,
            {
                "algorithm": model_id,
                "threshold": threshold,
                "calibration": coefficients,
                "release": release,
                "created_at": datetime.now(UTC).isoformat(),
                "dataset_sha256": dataset["prepared_sha256"],
                "license": "Local experiment derived from CIC-IDS2017. Cite the dataset and paper.",
            },
            document,
        )
        by_family = {}
        for iid, label in enumerate(dataset["labels"]):
            rows = test_rows & (family == iid)
            if iid and rows.any():
                by_family[label] = {
                    "rows": int(rows.sum()),
                    "recall": float((scores[rows] >= threshold).mean()),
                }
        results[model_id] = {
            "release": release,
            "threshold": threshold,
            "validation": validation,
            "test": test,
            "test_positive_families": by_family,
        }
    result = {"dataset": dataset, "validation_selection": best, "models": results}
    write_json(report, result)
    return result
