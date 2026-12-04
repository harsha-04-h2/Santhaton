"""Smoke test against real local weights; no training or network downloads."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from classifier.app import DEFAULT_MODEL_DIR, create_app


def test_missing_model_reports_unavailable(monkeypatch):
    monkeypatch.setenv("VERITAS_MODEL_DIR", str(Path(__file__).parent / "missing-model"))
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 503
        assert client.post("/predict", json={"text": "A factual statement."}).status_code == 503
        assert client.post("/predict", json={"text": "  "}).status_code == 422


@pytest.mark.skipif(not (DEFAULT_MODEL_DIR / "model.safetensors").exists() or
                    (DEFAULT_MODEL_DIR / "model.safetensors").stat().st_size < 1_000_000,
                    reason="Actual Git LFS weights are not installed")
def test_real_model_inference(monkeypatch):
    monkeypatch.setenv("VERITAS_MODEL_DIR", str(DEFAULT_MODEL_DIR))
    monkeypatch.setenv("VERITAS_CLASSIFIER_DEVICE", "cpu")
    monkeypatch.delenv("VERITAS_CLASSIFIER_API_KEY", raising=False)
    with TestClient(create_app()) as client:
        health = client.get("/health")
        assert health.status_code == 200, health.text
        assert health.json()["device"] == "cpu"
        for text in ["NASA launched the James Webb Space Telescope on December 25, 2021.",
                     "BREAKING: Scientists say the moon is made of cheese, according to an anonymous social media post."]:
            response = client.post("/predict", json={"text": text})
            assert response.status_code == 200, response.text
            result = response.json()
            print(f"\nREAL MODEL OUTPUT: {text}\n{result}")
            assert abs(result["fake_score"] + result["real_score"] - 1) < 1e-5
            assert result["predicted_label"] == ("FAKE" if result["fake_score"] >= result["real_score"] else "REAL")
            assert result["confidence"] == max(result["fake_score"], result["real_score"])
        assert client.post("/predict", json={"text": ""}).status_code == 422
