"""Extract visible text from a validated screenshot."""
from io import BytesIO

import numpy as np
from PIL import Image, UnidentifiedImageError

from services.video_service import _get_easyocr_reader


def extract_image_text(data: bytes) -> str:
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Only PNG, JPEG and WebP images are supported.")
            if image.width * image.height > 16_000_000:
                raise ValueError("Image exceeds 16 megapixels.")
            pixels = np.array(image.convert("RGB"))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid image file.") from exc
    return "\n".join(_get_easyocr_reader().readtext(pixels, detail=0)).strip()
