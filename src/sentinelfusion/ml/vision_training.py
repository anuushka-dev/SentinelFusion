import hashlib
import json
import math
import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import torch
from pydantic import BaseModel, ConfigDict, Field
from torchvision.transforms.functional import to_tensor

from sentinelfusion.core.files import digest, write_json
from sentinelfusion.vision import WEIGHTS_NAME, WEIGHTS_SHA256, Detector, build_detector, load_rgb


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    image: str
    scene: str
    split: Literal["train", "validation", "test"]
    boxes: list[tuple[float, float, float, float]] = Field(max_length=100)


class ImageDataset(BaseModel):
    consent_and_rights_confirmed: Literal[True]
    license: Annotated[str, Field(min_length=1)]
    images: Annotated[list[Annotation], Field(min_length=3, max_length=10_000)]


def read_dataset(manifest: Path) -> tuple[Path, ImageDataset, str]:
    if manifest.stat().st_size > 8_000_000:
        raise ValueError("Vision annotation manifest exceeds the accepted size")
    encoded = manifest.read_bytes()
    dataset = ImageDataset.model_validate_json(encoded)
    scenes: dict[str, str] = {}
    images: dict[str, str] = {}
    for row in dataset.images:
        if scenes.setdefault(row.scene, row.split) != row.split:
            raise ValueError("A scene crosses split boundaries")
        path = (manifest.parent / row.image).resolve()
        if not path.is_relative_to(manifest.parent.resolve()) or path.stat().st_size > 8_000_000:
            raise ValueError("Image path or size violates the consented dataset boundary")
        fingerprint = digest(path)
        if fingerprint in images:
            raise ValueError("Repeated image in annotation manifest")
        images[fingerprint] = row.split
        for x1, y1, x2, y2 in row.boxes:
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError("Person boxes must be valid normalized xyxy coordinates")
    if set(scenes.values()) != {"train", "validation", "test"}:
        raise ValueError("The vision dataset must include three scene-separated splits")
    fingerprint = hashlib.sha256(encoded + "".join(sorted(images)).encode("ascii")).hexdigest()
    return manifest.parent, dataset, fingerprint


def save_checkpoint(directory: Path, data: Any) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".pth", delete=False) as stream:
        staged = Path(stream.name)
        try:
            torch.save(data, stream)
            stream.close()
            sha = digest(staged)
            staged.replace(directory / f"{sha}.pth")
            return sha
        finally:
            staged.unlink(missing_ok=True)


def train_vision(
    manifest: Path,
    weights: Path,
    method: Literal["fine-tune", "scratch"],
    device: str,
    epochs: int,
    resume: bool = False,
) -> dict[str, Any]:
    base, dataset, fingerprint = read_dataset(manifest)
    if not 1 <= epochs <= 50:
        raise ValueError("Epochs must be between 1 and 50")
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("Configured CUDA is unavailable")
    torch.manual_seed(42)
    if device == "cpu":
        torch.set_num_threads(min(torch.get_num_threads(), 2))
    classes = 91 if method == "fine-tune" else 2
    model = build_detector(classes)
    if method == "fine-tune":
        path = weights / WEIGHTS_NAME
        if digest(path) != WEIGHTS_SHA256:
            raise ValueError("Fine-tuning requires the approved pretrained artifact")
        model.load_state_dict(torch.load(path, weights_only=True, map_location="cpu"))
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.0002)
    epoch_losses: list[float] = []
    if resume:
        metadata = weights / "vision-experiment.json"
        if metadata.stat().st_size > 64_000:
            raise ValueError("Checkpoint metadata exceeds its size limit")
        saved = json.loads(metadata.read_text(encoding="utf-8"))
        sha = saved["checkpoint_sha256"]
        if (
            saved["dataset_sha256"] != fingerprint
            or saved["method"] != method
            or len(sha) != 64
            or any(char not in "0123456789abcdef" for char in sha)
        ):
            raise ValueError("Checkpoint dataset or training method differs")
        checkpoint_path = weights / f"{sha}.pth"
        if checkpoint_path.stat().st_size > 128_000_000 or digest(checkpoint_path) != sha:
            raise ValueError("Training checkpoint digest or size is invalid")
        checkpoint = torch.load(checkpoint_path, weights_only=True, map_location="cpu")
        model.load_state_dict(checkpoint["model"], strict=True)
        optimizer.load_state_dict(checkpoint["optimizer"])
        epoch_losses = list(checkpoint["losses"])
    if len(epoch_losses) >= epochs:
        raise ValueError("Set epochs above the checkpoint's completed epoch count")
    for _ in range(len(epoch_losses), epochs):
        model.train()
        for layer in model.modules():
            if isinstance(layer, torch.nn.modules.batchnorm._BatchNorm):
                layer.eval()
        losses = []
        for row in (row for row in dataset.images if row.split == "train"):
            image = load_rgb((base / row.image).read_bytes(), max_bytes=8_000_000)
            image.thumbnail((640, 640))
            factors = torch.tensor(
                [image.width, image.height, image.width, image.height], device=device
            )
            boxes = torch.tensor(row.boxes, dtype=torch.float32, device=device).reshape(-1, 4)
            labels = torch.ones(len(boxes), dtype=torch.int64, device=device)
            optimizer.zero_grad()
            loss = sum(
                model(
                    [to_tensor(image).to(device)], [{"boxes": boxes * factors, "labels": labels}]
                ).values()
            )
            if not math.isfinite(float(loss.detach())):
                raise ValueError("Non-finite training loss")
            loss.backward()
            optimizer.step()
            losses.append(float(loss.detach()))
        epoch_losses.append(sum(losses) / len(losses))
        weights_sha = save_checkpoint(weights, model.state_dict())
        checkpoint_sha = save_checkpoint(
            weights,
            {
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "losses": epoch_losses,
            },
        )
        write_json(
            weights / "vision-experiment.json",
            {
                "sha256": weights_sha,
                "checkpoint_sha256": checkpoint_sha,
                "classes": classes,
                "method": method,
                "status": "experimental",
                "dataset_sha256": fingerprint,
                "license": dataset.license,
            },
        )
    return {
        "training_losses": epoch_losses,
        "evaluation": evaluate(manifest, weights, "ssdlite-experimental", device),
    }


Box = tuple[float, float, float, float]
Detection = tuple[float, float, float, float, float]


def overlap(left: Box, right: Box) -> float:
    x1, y1 = max(left[0], right[0]), max(left[1], right[1])
    x2, y2 = min(left[2], right[2]), min(left[3], right[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if intersection == 0:
        return 0.0
    area = (left[2] - left[0]) * (left[3] - left[1]) + (right[2] - right[0]) * (right[3] - right[1])
    return intersection / (area - intersection)


def match_detections(
    truth: list[list[Box]], results: list[list[Detection]], cutoff: float
) -> list[tuple[float, bool]]:
    matched: set[tuple[int, int]] = set()
    scored = sorted(
        ((box[4], frame, box[:4]) for frame, boxes in enumerate(results) for box in boxes),
        key=lambda item: item[0],
        reverse=True,
    )
    hits = []
    for score, frame, prediction in scored:
        match = max(
            (
                (overlap(prediction, box), index)
                for index, box in enumerate(truth[frame])
                if (frame, index) not in matched
            ),
            default=(0.0, -1),
        )
        if match[0] >= cutoff:
            matched.add((frame, match[1]))
        hits.append((score, match[0] >= cutoff))
    return hits


def detection_metrics(truth: list[list[Box]], results: list[list[Detection]]) -> dict[str, Any]:
    positives = sum(map(len, truth))
    scores: list[float] = []
    precision_at_threshold = recall_at_threshold = None
    for cutoff in np.linspace(0.5, 0.95, 10):
        hits = match_detections(truth, results, float(cutoff))
        if not positives:
            break
        if cutoff == 0.5:
            selected = [hit for score, hit in hits if score >= 0.55]
            precision_at_threshold = sum(selected) / max(len(selected), 1)
            recall_at_threshold = sum(selected) / positives
        if not hits:
            scores.append(0.0)
            continue
        tp = np.cumsum([hit for _, hit in hits])
        precision = tp / np.arange(1, len(hits) + 1)
        envelope = np.maximum.accumulate(precision[::-1])[::-1]
        points = np.searchsorted(tp / positives, np.linspace(0, 1, 101))
        scores.append(float(np.r_[envelope, 0.0][points].mean()))
    return {
        "person_ap50": scores[0] if scores else None,
        "person_map50_95": sum(scores) / len(scores) if scores else None,
        "precision_at_score_055": precision_at_threshold,
        "recall_at_score_055": recall_at_threshold,
        "annotated_people": positives,
    }


def evaluate(manifest: Path, weights: Path, model_id: str, device: str) -> dict[str, Any]:
    base, dataset, _ = read_dataset(manifest)
    detector = Detector(weights, model_id, device, 0.001)
    report: dict[str, Any] = {}
    for split in ("validation", "test"):
        rows = [row for row in dataset.images if row.split == split]
        truth = [row.boxes for row in rows]
        predictions = [
            detector.detect(load_rgb((base / row.image).read_bytes(), max_bytes=8_000_000))
            for row in rows
        ]
        errors = [
            abs(sum(box[4] >= 0.55 for box in boxes) - len(annotations))
            for boxes, annotations in zip(predictions, truth, strict=True)
        ]
        report[split] = {
            "count_mae": sum(errors) / len(errors),
            "exact_count_rate": errors.count(0) / len(errors),
            "images": len(errors),
            **detection_metrics(truth, predictions),
        }
    return report
