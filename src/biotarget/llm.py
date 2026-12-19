"""OpenAI-compatible async LLM client enforcing real API calls and optional temperature handling."""

from __future__ import annotations

import json
import re
from typing import Any

from openai import AsyncOpenAI, BadRequestError

from biotarget.config import Settings


class LLMClient:
    """Thin wrapper over AsyncOpenAI supporting DeepSeek/OpenAI/SiliconFlow/compatible gateways."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: AsyncOpenAI | None = None

    def is_configured(self) -> bool:
        return bool(self.settings.llm_api_key.strip())

    def _get_client(self) -> AsyncOpenAI:
        if not self.is_configured():
            raise RuntimeError(
                "LLM_API_KEY is required. Configure LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL in .env."
            )
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.llm_api_key.strip(),
                base_url=self.settings.llm_base_url.strip().rstrip("/"),
                timeout=self.settings.llm_timeout_seconds,
            )
        return self._client

    async def complete_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2400,
    ) -> tuple[str, dict[str, int]]:
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self.settings.llm_model.strip(),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": max_tokens,
        }
        if self.settings.llm_temperature is not None:
            kwargs["temperature"] = self.settings.llm_temperature

        try:
            resp = await client.chat.completions.create(**kwargs)
        except BadRequestError as exc:
            # Some reasoning/next-gen models reject custom temperature parameters.
            if "temperature" in kwargs and "temperature" in str(exc).lower():
                kwargs.pop("temperature", None)
                resp = await client.chat.completions.create(**kwargs)
            else:
                raise

        content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        usage = resp.usage
        usage_dict = {
            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
        }
        return content, usage_dict

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 1200,
    ) -> tuple[dict[str, Any], dict[str, int]]:
        text, usage = await self.complete_text(
            system_prompt + "\n\nRespond strictly with a single valid JSON object. No markdown fences.",
            user_prompt,
            max_tokens=max_tokens,
        )
        return extract_json_object(text), usage


def extract_json_object(text: str) -> dict[str, Any]:
    """Robustly extract the first JSON object from an LLM text response."""
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S | re.I)
    if fence_match:
        cleaned = fence_match.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"LLM did not return a JSON object: {text[:240]}")
    return json.loads(cleaned[start : end + 1])
