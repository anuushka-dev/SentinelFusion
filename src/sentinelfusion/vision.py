import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from sentinelfusion.core.files import digest

WEIGHTS_NAME = "ssdlite320_mobilenet_v3_large_coco-a79551df.pth"
WEIGHTS_SHA256 = "a79551df90c79834bcd3bb3845ef9d966b5449a3a9b2833ae8404778ca5d65d2"
WEIGHTS_URL = f"https://download.pytorch.org/models/{WEIGHTS_NAME}"
MAX_FRAME_BYTES = 512 * 1024
MAX_PIXELS = 2_000_000


def load_rgb(data: bytes, max_bytes: int = MAX_FRAME_BYTES) -> Image.Image:
    if not data or len(data) > max_bytes:
        raise ValueError("Image exceeds the accepted byte limit")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as original:
            if (
                original.width * original.height > MAX_PIXELS
                or original.width < 16
                or original.height < 16
            ):
                raise ValueError("Image resolution is outside the accepted range")
            return original.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Image is not a supported JPEG or PNG") from exc


def install_pretrained(source: Path, destination: Path) -> Path:
    if source.stat().st_size > 32_000_000 or digest(source) != WEIGHTS_SHA256:
        raise ValueError("TorchVision weight digest or size does not match the approved artifact")
    destination.mkdir(parents=True, exist_ok=True)
    installed = destination / WEIGHTS_NAME
    with tempfile.NamedTemporaryFile(dir=destination, delete=False) as target:
        staged = Path(target.name)
        try:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, target)
            target.close()
            if digest(staged) != WEIGHTS_SHA256:
                raise ValueError("Weight content changed during copy")
            staged.replace(installed)
        finally:
            staged.unlink(missing_ok=True)
    return installed


def build_detector(classes: int = 91) -> Any:
    from torchvision.models.detection import ssdlite320_mobilenet_v3_large

    return ssdlite320_mobilenet_v3_large(
        weights=None, weights_backbone=None, num_classes=classes, detections_per_img=100
    )


class Detector:
    def __init__(self, directory: Path, model_id: str, device: str, threshold: float) -> None:
        import torch

        self.model_id = model_id
        self.threshold = threshold
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("Configured CUDA vision runtime cannot access a GPU")
        self.device = "cuda" if device != "cpu" and torch.cuda.is_available() else "cpu"
        if self.device == "cpu":
            torch.set_num_threads(min(torch.get_num_threads(), 2))
        if model_id == "ssdlite-coco":
            artifact = directory / WEIGHTS_NAME
            expected, classes = WEIGHTS_SHA256, 91
        elif model_id == "ssdlite-experimental":
            meta_file = directory / "vision-experiment.json"
            if meta_file.stat().st_size > 64_000:
                raise ValueError("Vision experiment manifest exceeds size limit")
            metadata = json.loads(meta_file.read_text(encoding="utf-8"))
            expected, classes = metadata["sha256"], int(metadata["classes"])
            if (
                classes not in {2, 91}
                or len(expected) != 64
                or any(ch not in "0123456789abcdef" for ch in expected)
            ):
                raise ValueError("Invalid experiment manifest")
            artifact = directory / f"{expected}.pth"
        else:
            raise ValueError("Unknown vision model")
        if artifact.stat().st_size > 32_000_000:
            raise ValueError("Vision artifact exceeds the accepted size")
        raw = artifact.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Vision artifact digest mismatch")
        self.version = expected
        self.model = build_detector(classes)
        weights = torch.load(io.BytesIO(raw), map_location="cpu", weights_only=True)
        self.model.load_state_dict(weights, strict=True)
        self.model.eval().to(self.device)

    def detect(self, image: Image.Image) -> list[tuple[float, float, float, float, float]]:
        import torch
        from torchvision.transforms.functional import to_tensor

        # Downsample in memory while preserving aspect ratio. Source frames are never stored.
        image.thumbnail((640, 640))
        with torch.inference_mode():
            output = self.model([to_tensor(image).to(self.device)])[0]
            # A bounded detector output needs one device transfer. Filter on the CPU.
            rows = (
                torch.cat(
                    (output["boxes"], output["scores"][:, None], output["labels"][:, None]), dim=1
                )
                .cpu()
                .tolist()
            )
        return [
            (x1 / image.width, y1 / image.height, x2 / image.width, y2 / image.height, float(score))
            for x1, y1, x2, y2, score, label in rows
            if label == 1 and score >= self.threshold
        ]
