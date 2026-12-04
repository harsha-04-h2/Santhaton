"""Adapter for the teammate's separately hosted trained classifier."""
import httpx
from urllib.parse import urlsplit

from config import Settings
from schemas import NLPClassification


async def classify(text: str, settings: Settings) -> NLPClassification:
    endpoint = settings.nlp_api_url.strip() or settings.distilbert_api_url.strip()
    if not endpoint:
        raise ValueError("DISTILBERT_API_URL is not configured; classifier unavailable.")
    headers = {"Authorization": f"Bearer {settings.nlp_api_key}"} if settings.nlp_api_key else {}
    loopback = urlsplit(endpoint).hostname in {"127.0.0.1", "localhost", "::1"}
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=not loopback) as client:
        response = await client.post(endpoint, json={"text": text}, headers=headers)
        response.raise_for_status()
        data = response.json()
        if "predicted_label" in data:
            data = {
                "label": data["predicted_label"],
                "fake_probability": data["fake_score"],
                "real_probability": data["real_score"],
                "confidence": data["confidence"],
                "inference_latency_ms": data["inference_time_ms"],
            }
        result = NLPClassification.model_validate(data)
        label = result.label.upper()
        expected = "FAKE" if result.fake_probability >= result.real_probability else "REAL"
        if label != expected or abs(result.confidence - max(result.fake_probability, result.real_probability)) > 0.02:
            raise ValueError("Invalid classifier label or confidence")
        return result.model_copy(update={"label": label})
