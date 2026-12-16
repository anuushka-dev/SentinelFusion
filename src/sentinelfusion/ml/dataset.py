import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from sentinelfusion.core.files import digest, write_json
from sentinelfusion.network.features import DATASET_COLUMNS, FEATURE_MAXIMA, FEATURE_VERSION

ARCHIVE_MEMBER = "Cyber_Risk_Detection_System/data/processed/combined_cleaned.parquet"
SOURCE_SHA256 = "7cb48d9995a1236462a325781be9703852def4bcdcbdf47e40fbcf02c5ba17b8"
SOURCE_BYTES = 318_287_646
SEED = 42


def read_archive(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as contents:
        member = contents.getinfo(ARCHIVE_MEMBER)
        if member.file_size != SOURCE_BYTES:
            raise ValueError("Archive member size does not match the audited source")
        with contents.open(member) as origin, destination.open("wb") as target:
            shutil.copyfileobj(origin, target, length=1 << 20)
    if digest(destination) != SOURCE_SHA256:
        raise ValueError("Archive member differs from the audited source SHA-256")


def load_columns(parquet: Path) -> tuple[Any, Any, list[str], int]:
    pieces = []
    target = []
    label_ids: dict[str, int] = {"BENIGN": 0}
    rows = 0
    for batch in pq.ParquetFile(parquet).iter_batches(
        columns=[*DATASET_COLUMNS, "Label"], batch_size=128_000
    ):
        key = np.column_stack(
            [batch.column(i).to_numpy(zero_copy_only=False) for i in range(len(DATASET_COLUMNS))]
        )
        label = np.array(
            [(value or "").strip().upper() for value in batch.column(4).to_pylist()], dtype=str
        )
        rows += len(label)
        valid = (
            np.isfinite(key).all(axis=1)
            & (key >= [0, 1, 0, 0]).all(axis=1)
            & (key <= FEATURE_MAXIMA).all(axis=1)
            & (key == np.floor(key)).all(axis=1)
            & (label != "")
        )
        pieces.append(key[valid].astype(np.uint64))
        unique, indexes = np.unique(label[valid], return_inverse=True)
        ids = np.array([label_ids.setdefault(name, len(label_ids)) for name in unique], np.uint16)
        target.append(ids[indexes])
    return np.concatenate(pieces), np.concatenate(target), list(label_ids), rows


def unique_groups(key: Any, family: Any) -> tuple[Any, Any, int, int]:
    """Keep one row per feature vector and discard groups with conflicting binary labels."""
    if len(key) == 0:
        raise ValueError("Dataset contains no valid rows")
    order = np.lexsort((family, key[:, 3], key[:, 2], key[:, 1], key[:, 0]))
    key, family = key[order], family[order]
    starts = np.r_[0, np.flatnonzero((key[1:] != key[:-1]).any(axis=1)) + 1]
    sizes = np.diff(np.r_[starts, len(key)])
    binary = family != 0
    conflicted = np.minimum.reduceat(binary, starts) != np.maximum.reduceat(binary, starts)
    keep = starts[~conflicted]
    return key[keep], family[keep], int(sizes[conflicted].sum()), len(key) - len(starts)


def group_hash(key: Any, seed: int) -> Any:
    value = np.full(len(key), seed, dtype=np.uint64)
    for column in key.T:
        value = (value ^ column) + np.uint64(0x9E3779B97F4A7C15)
        value = (value ^ (value >> 30)) * np.uint64(0xBF58476D1CE4E5B9)
        value = (value ^ (value >> 27)) * np.uint64(0x94D049BB133111EB)
        value ^= value >> 31
    return value


def prepare(archive: Path, output: Path, limit: int = 150_000) -> dict[str, Any]:
    if limit < 1_000:
        raise ValueError("Use at least 1,000 rows for a meaningful grouped evaluation")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sentinelfusion-data-") as tmp:
        local = Path(tmp) / "audited.parquet"
        read_archive(archive, local)
        key, family, labels, rows = load_columns(local)
    invalid = rows - len(key)
    key, family, conflicts, duplicates = unique_groups(key, family)
    buckets = group_hash(key, SEED) % 100
    split = np.where(buckets < 70, 0, np.where(buckets < 90, 1, 2)).astype(np.uint8)
    if len(key) > limit:
        order = np.argsort(group_hash(key, SEED + 1), stable=True)[:limit]
        key, family, split = key[order], family[order], split[order]
    counts = {}
    for index, name in enumerate(("train", "validation", "test")):
        y = family[split == index]
        if not np.any(y == 0) or not np.any(y > 0):
            raise ValueError(f"Split {name} requires both binary labels")
        counts[name] = {
            "rows": len(y),
            "benign": int((y == 0).sum()),
            "positive": int((y > 0).sum()),
        }
    with tempfile.NamedTemporaryFile(dir=output, suffix=".npz", delete=False) as f:
        staged = Path(f.name)
        try:
            # Separate .npy members contain only fixed-width numeric arrays.
            np.savez_compressed(f, features=key, family=family, split=split)
            f.close()
            staged.replace(output / "prepared.npz")
        finally:
            staged.unlink(missing_ok=True)
    manifest = {
        "source_sha256": SOURCE_SHA256,
        "archive_member": ARCHIVE_MEMBER,
        "source_bytes": SOURCE_BYTES,
        "source_rows": rows,
        "invalid_rows": invalid,
        "conflicting_rows": conflicts,
        "duplicate_rows_before_conflict_removal": duplicates,
        "feature_version": FEATURE_VERSION,
        "group_strategy": "exact model input vector, one row per non-conflicting binary label group",
        "seed": SEED,
        "row_limit": limit,
        "labels": labels,
        "counts": counts,
        "prepared_sha256": digest(output / "prepared.npz"),
    }
    write_json(output / "manifest.json", manifest)
    return manifest


def validate_prepared(path: Path) -> dict[str, Any]:
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest["feature_version"] != FEATURE_VERSION
        or digest(path / "prepared.npz") != manifest["prepared_sha256"]
    ):
        raise ValueError("Prepared dataset manifest or digest is incompatible")
    with np.load(path / "prepared.npz", allow_pickle=False) as source:
        features, families, split = source["features"], source["family"], source["split"]
        total = 0
        for index, name in enumerate(("train", "validation", "test")):
            selected = families[split == index]
            expected = manifest["counts"][name]
            if (
                len(selected) != expected["rows"]
                or (selected == 0).sum() != expected["benign"]
                or (selected > 0).sum() != expected["positive"]
            ):
                raise ValueError(f"Split {name} does not match the manifest")
            total += len(selected)
        if (
            features.shape != (total, len(DATASET_COLUMNS))
            or len(np.unique(features, axis=0)) != total
        ):
            raise ValueError("Prepared features contain duplicate groups or invalid shape")
    return dict(manifest)
