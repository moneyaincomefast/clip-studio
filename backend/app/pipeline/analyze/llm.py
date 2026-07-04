"""Local LLM client (Ollama) with schema-constrained JSON output."""

from __future__ import annotations

import json
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.core.errors import DependencyUnavailableError
from app.core.logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


class OllamaClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = settings.ollama_base_url
        self.model = settings.models.llm.model
        self.temperature = settings.models.llm.temperature

    def generate_structured(
        self,
        response_model: type[T],
        *,
        system: str,
        prompt: str,
        temperature: float | None = None,
        retries: int = 2,
        timeout: float = 600.0,
    ) -> T:
        """Chat completion constrained to `response_model`'s JSON schema."""
        schema = response_model.model_json_schema()
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                raw = self._chat(system, prompt, schema, temperature, timeout)
                return response_model.model_validate_json(raw)
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                logger.warning("llm_invalid_json", attempt=attempt, error=str(exc)[:200])
                prompt = (
                    f"{prompt}\n\nYour previous response was invalid JSON for the required "
                    f"schema ({str(exc)[:300]}). Respond with valid JSON only."
                )
        raise DependencyUnavailableError(
            f"LLM failed to produce valid structured output after {retries + 1} attempts: "
            f"{last_error}"
        )

    def _chat(
        self,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        temperature: float | None,
        timeout: float,
    ) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": schema,
            "stream": False,
            "options": {
                "temperature": self.temperature if temperature is None else temperature,
                # Map windows fit comfortably in 8k; a 16k KV cache doubled
                # memory pressure on the 16 GB machine and slowed prefill.
                "num_ctx": 8192,
                # Hard bound on runaway schema-constrained generation.
                "num_predict": 3072,
            },
            # Keep the model resident between per-window calls of one job.
            "keep_alive": "15m",
            # qwen3 emits <think> blocks unless disabled; structured output needs raw JSON.
            "think": False,
        }
        try:
            resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=timeout)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise DependencyUnavailableError(f"Ollama request failed: {exc}") from exc
        return resp.json()["message"]["content"]
