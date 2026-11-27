"""Local store for images uploaded from the editor."""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from PIL import Image

from .fonts import DATA_DIR

IMAGE_DIR = DATA_DIR / "images"
_ID_RE = re.compile(r"^[0-9a-f]{20}\.[a-z]{2,4}$")
_EXT = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "BMP": "bmp", "WEBP": "webp", "TIFF": "tif", "PPM": "ppm"}


class ImageError(ValueError):
    pass


def save_image(data: bytes) -> str:
    """Stores an image (deduplicated by content hash) and returns its id."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format or ""
            probe.verify()
    except Exception as exc:
        raise ImageError(f"The file is not a valid image: {exc}") from exc
    ext = _EXT.get(fmt, "png")
    image_id = f"{hashlib.sha256(data).hexdigest()[:20]}.{ext}"
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    target = IMAGE_DIR / image_id
    if not target.exists():
        target.write_bytes(data)
    return image_id


def image_path(image_id: str) -> Path:
    if not isinstance(image_id, str) or not _ID_RE.match(image_id):
        raise ImageError("Invalid image id")
    path = IMAGE_DIR / image_id
    if not path.is_file():
        raise ImageError("The image no longer exists; please upload it again")
    return path
