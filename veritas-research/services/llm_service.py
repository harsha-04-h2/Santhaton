"""Asynchronous local LLM client using AsyncOpenAI SDK connected to LM Studio."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Dict, Optional, Type, TypeVar

from openai import AsyncOpenAI, BadRequestError
from pydantic import BaseModel

from config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def sanitize_untrusted_text(text: str, max_chars: int = 8000) -> str:
    """
    Sanitize retrieved webpage text before placing it in an LLM prompt.
    Strips control characters and neutralizes tag breakout attempts while preserving verbatim quotes.
    """
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    cleaned = cleaned.replace("</untrusted_webpage_content>", "[/untrusted_webpage_content]")
    cleaned = cleaned.replace("<untrusted_webpage_content>", "[untrusted_webpage_content]")
    return cleaned[:max_chars]


class LLMService:
    """Async structured-output LLM client backed exclusively by local LM Studio via AsyncOpenAI."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._semaphore = asyncio.Semaphore(settings.llm_max_concurrency)
        self._client = AsyncOpenAI(
            base_url=settings.llm_base_url.strip(),
            api_key=settings.llm_api_key.strip() or "lm-studio",
            timeout=settings.llm_timeout,
        )
        self._supports_json_schema: Optional[bool] = None

    @staticmethod
    def _extract_json_text(raw_text: str) -> str:
        text = raw_text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            text = text.strip()
        if not text.startswith("{"):
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1 and end > start:
                text = text[start : end + 1]
        return text.strip()

    async def generate_structured(
        self,
        *,
        prompt: str,
        system_instruction: str,
        response_schema: Type[T],
        temperature: Optional[float] = None,
    ) -> T:
        """Call local LM Studio asynchronously via AsyncOpenAI and validate against a Pydantic schema."""
        if not self.settings.has_llm_config:
            raise RuntimeError("LLM_BASE_URL and LLM_MODEL must be configured.")

        schema_json = json.dumps(
            response_schema.model_json_schema(), ensure_ascii=False, separators=(",", ":")
        )
        full_system = (
            f"{system_instruction}\n\n"
            "CRITICAL OUTPUT FORMAT:\n"
            "Respond ONLY with a single valid JSON object (no markdown fences, no extra commentary) "
            "strictly conforming to this JSON Schema:\n"
            f"{schema_json}"
        )

        temp = self.settings.llm_temperature if temperature is None else temperature
        attempts = max(1, self.settings.api_retry_attempts + 1)
        last_exc: Optional[Exception] = None

        for attempt in range(attempts):
            try:
                kwargs: Dict[str, Any] = {
                    "model": self.settings.llm_model,
                    "temperature": temp,
                    "messages": [
                        {"role": "system", "content": full_system},
                        {"role": "user", "content": prompt},
                    ],
                }
                if self._supports_json_schema is not False:
                    kwargs["response_format"] = {
                        "type": "json_schema",
                        "json_schema": {
                            "name": response_schema.__name__,
                            "schema": response_schema.model_json_schema(),
                        },
                    }

                async with self._semaphore:
                    try:
                        completion = await asyncio.wait_for(
                            self._client.chat.completions.create(**kwargs),
                            timeout=self.settings.llm_timeout,
                        )
                        if "response_format" in kwargs:
                            self._supports_json_schema = True
                    except BadRequestError:
                        if "response_format" in kwargs:
                            self._supports_json_schema = False
                            kwargs.pop("response_format", None)
                            completion = await asyncio.wait_for(
                                self._client.chat.completions.create(**kwargs),
                                timeout=self.settings.llm_timeout,
                            )
                        else:
                            raise

                content = completion.choices[0].message.content or ""
                if not content.strip():
                    raise ValueError("Local LM Studio model returned an empty response.")

                json_text = self._extract_json_text(content)
                return response_schema.model_validate_json(json_text)

            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Local LLM call (%s) attempt %d/%d failed: %s",
                    self.settings.llm_model,
                    attempt + 1,
                    attempts,
                    exc,
                )
                if attempt < attempts - 1:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                break

        raise RuntimeError(
            f"Local LM Studio generation failed after {attempts} attempts: {last_exc}"
        )
