import hashlib
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from sentinelfusion.network.features import FEATURE_NAMES, FlowFeatures

MAX_COMPRESSED_BYTES = 8 * 1024 * 1024
MAX_EXPANDED_BYTES = 24 * 1024 * 1024
ROWS_PER_CLASS = 3


def held_out_flows(path: Path, expected_sha256: str) -> list[FlowFeatures]:
    """Return a small, reproducible sample from the model's own prepared dataset."""
    with path.open("rb") as source:
        encoded = source.read(MAX_COMPRESSED_BYTES + 1)
    if (
        len(encoded) > MAX_COMPRESSED_BYTES
        or hashlib.sha256(encoded).hexdigest() != expected_sha256
    ):
        raise ValueError("Prepared replay data does not match the selected model")
    with ZipFile(BytesIO(encoded)) as archive:
        if (
            sorted(archive.namelist()) != ["family.npy", "features.npy", "split.npy"]
            or sum(member.file_size for member in archive.infolist()) > MAX_EXPANDED_BYTES
        ):
            raise ValueError("Prepared replay data exceeds its array contract")
    with np.load(BytesIO(encoded), allow_pickle=False) as data:
        features, family, split = data["features"], data["family"], data["split"]
    if (
        split.ndim != 1
        or family.shape != split.shape
        or features.shape != (len(split), len(FEATURE_NAMES))
        or any(array.dtype.kind != "u" for array in (features, family, split))
    ):
        raise ValueError("Prepared replay arrays do not match the feature contract")
    benign = np.flatnonzero((split == 2) & (family == 0))[:ROWS_PER_CLASS]
    positive = np.flatnonzero((split == 2) & (family > 0))[:ROWS_PER_CLASS]
    if len(benign) < ROWS_PER_CLASS or len(positive) < ROWS_PER_CLASS:
        raise ValueError("Prepared replay data has too few held-out rows")
    return [
        FlowFeatures(**dict(zip(FEATURE_NAMES, map(int, features[index]), strict=True)))
        for index in np.column_stack((benign, positive)).ravel()
    ]
