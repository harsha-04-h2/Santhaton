"""Standalone verification script to test local LM Studio connectivity and inference via AsyncOpenAI."""

from __future__ import annotations

import asyncio
import time

from openai import AsyncOpenAI

from config import get_settings


async def main() -> None:
    settings = get_settings()
    print(f"Connecting to LM Studio at: {settings.llm_base_url}")
    print(f"Model: {settings.llm_model}")

    client = AsyncOpenAI(
        base_url=settings.llm_base_url.strip(),
        api_key=settings.llm_api_key.strip() or "lm-studio",
        timeout=settings.llm_timeout,
    )

    t0 = time.perf_counter()
    models = await client.models.list()
    model_ids = [m.id for m in models.data]
    print(f"Available models ({len(model_ids)}): {model_ids}")

    completion = await client.chat.completions.create(
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        messages=[
            {"role": "system", "content": "You are a concise fact-checking assistant."},
            {
                "role": "user",
                "content": "In one short sentence, state what year the James Webb Space Telescope launched.",
            },
        ],
    )
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    reply = (completion.choices[0].message.content or "").strip()
    print(f"Response ({elapsed_ms} ms): {reply}")


if __name__ == "__main__":
    asyncio.run(main())
