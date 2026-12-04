"""Run the existing trained classifier as an isolated FastAPI service."""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import anyio
from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger("veritas.classifier")
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "veritas-ml" / "models" / "veritas-distilbert"
LABELS = {0: "FAKE", 1: "REAL"}


class PredictionInput(BaseModel):
    text: str = Field(min_length=1, max_length=50_000)

    @field_validator("text")
    @classmethod
    def strip_text(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("text must not be empty")
        return text.strip()


class Prediction(BaseModel):
    predicted_label: Literal["FAKE", "REAL"]
    fake_score: float = Field(ge=0, le=1)
    real_score: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    inference_time_ms: float = Field(ge=0)


class Classifier:
    def __init__(self, directory: Path, device: str) -> None:
        weight = directory / "model.safetensors"
        if not weight.is_file() or weight.stat().st_size < 1_000_000:
            raise RuntimeError("Model weights are missing or still a Git LFS pointer; run git lfs pull in veritas-ml.")
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        if device not in {"cpu", "cuda"}:
            raise ValueError("VERITAS_CLASSIFIER_DEVICE must be cpu or cuda")
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable")
        if device == "cpu":
            torch.set_num_threads(max(1, min(8, int(os.getenv("VERITAS_CPU_THREADS", "4")))))
        self.torch = torch
        self.device = device
        self.tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            directory, local_files_only=True, use_safetensors=True
        )
        if self.model.config.id2label != LABELS or self.model.config.num_labels != 2:
            raise RuntimeError("Classifier label mapping is not 0=FAKE, 1=REAL")
        if self.model.config.model_type != "distilbert":
            raise RuntimeError("The supplied model is not DistilBERT")
        self.model.to(device)
        self.model.eval()
        self.lock = threading.Lock()

    def predict(self, text: str) -> Prediction:
        started = time.perf_counter()
        with self.lock, self.torch.inference_mode():
            inputs = self.tokenizer(text, return_tensors="pt", truncation=True,
                                    padding="max_length", max_length=256)
            inputs = {key: val.to(self.device) for key, val in inputs.items()}
            probabilities = self.torch.softmax(self.model(**inputs).logits, dim=-1)[0].cpu().tolist()
        fake, real = map(float, probabilities)
        return Prediction(predicted_label="FAKE" if fake >= real else "REAL",
                          fake_score=fake, real_score=real, confidence=max(fake, real),
                          inference_time_ms=round((time.perf_counter() - started) * 1000, 2))


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.model = None
        app.state.device = os.getenv("VERITAS_CLASSIFIER_DEVICE", "cpu").lower()
        directory = Path(os.getenv("VERITAS_MODEL_DIR", str(DEFAULT_MODEL_DIR))).expanduser().resolve()
        try:
            app.state.model = await anyio.to_thread.run_sync(Classifier, directory, app.state.device)
            logger.info("DistilBERT ready on %s", app.state.device)
        except Exception:
            logger.exception("Classifier failed to load; /health will report unavailable")
        yield

    app = FastAPI(title="VERITAS DistilBERT Classifier", lifespan=lifespan)

    @app.get("/health")
    def health(response: Response):
        ready = getattr(app.state, "model", None) is not None
        if not ready:
            response.status_code = 503
        return {"status": "ok" if ready else "unavailable", "ready": ready,
                "model_loaded": ready, "model": "veritas-distilbert", "device": getattr(app.state, "device", "cpu")}

    @app.post("/predict", response_model=Prediction)
    def predict(payload: PredictionInput, authorization: str | None = Header(default=None)) -> Prediction:
        key = os.getenv("VERITAS_CLASSIFIER_API_KEY", "")
        if key and not secrets.compare_digest(authorization or "", f"Bearer {key}"):
            raise HTTPException(401, "Invalid classifier API key")
        model = getattr(app.state, "model", None)
        if model is None:
            raise HTTPException(503, "Trained model unavailable; check classifier startup logs and Git LFS weights.")
        try:
            return model.predict(payload.text)
        except Exception as error:
            logger.exception("Classifier inference failed")
            raise HTTPException(500, "Classifier inference failed") from error

    return app


app = create_app()
