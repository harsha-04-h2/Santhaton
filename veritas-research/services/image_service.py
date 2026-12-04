"""Extract visible text from an uploaded screenshot via the OCR.space cloud API.

No local OCR engine is used. The uploaded image bytes are sent to the
OCR.space REST API (server-side key from OCR_SPACE_API_KEY) and the parsed
text is returned verbatim for the classification + research pipeline.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

import httpx

from config import Settings

logger = logging.getLogger(__name__)

OCR_SPACE_URL = "https://api.ocr.space/parse/image"

# Magic-byte signatures for the supported formats (no local image library needed).
_SIGNATURES: Tuple[Tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
)


def detect_image_format(data: bytes) -> Tuple[str, str]:
    """Return (content_type, extension) from magic bytes; reject anything else."""
    for signature, content_type, ext in _SIGNATURES:
        if data.startswith(signature):
            return content_type, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    raise ValueError("Only PNG, JPEG and WebP images are supported.")


async def extract_image_text(
    data: bytes,
    *,
    settings: Settings,
    filename: str = "image",
    content_type: Optional[str] = None,
) -> str:
    """Send image bytes to OCR.space and return the extracted text verbatim."""
    if not data:
        raise ValueError("Uploaded image file is empty.")
    max_bytes = settings.max_image_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise ValueError(
            f"Uploaded image exceeds maximum size of {settings.max_image_upload_mb} MB."
        )
    detected_type, ext = detect_image_format(data)
    if not filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        filename = f"image{ext}"

    api_key = settings.ocr_space_api_key.strip()
    if not api_key:
        raise ValueError(
            "OCR_SPACE_API_KEY is not configured on the server; image text extraction is unavailable."
        )

    try:
        async with httpx.AsyncClient(timeout=settings.ocr_space_timeout_seconds) as client:
            response = await client.post(
                OCR_SPACE_URL,
                headers={"apikey": api_key},
                files={"file": (filename, data, content_type or detected_type)},
                data={
                    "OCREngine": "2",
                    "scale": "true",
                    "detectOrientation": "true",
                    "isTable": "false",
                },
            )
        response.raise_for_status()
        body = response.json()
    except httpx.HTTPStatusError as exc:
        raise ValueError(
            f"OCR.space request failed with HTTP {exc.response.status_code}."
        ) from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"OCR.space request failed: {exc}") from exc

    if body.get("IsErroredOnProcessing"):
        errors = body.get("ErrorMessage") or ["unknown OCR error"]
        raise ValueError(f"OCR.space could not process the image: {'; '.join(map(str, errors))}")

    results = body.get("ParsedResults") or []
    texts = [
        (r.get("ParsedText") or "").strip()
        for r in results
        if isinstance(r, dict)
    ]
    text = "\n".join(t for t in texts if t).strip()
    if not text:
        raise ValueError("No readable text could be extracted from the uploaded image.")
    return text
