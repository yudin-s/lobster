"""Унифицированный LLM-клиент (OpenAI-compatible / Ollama OpenAI)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Callable
from urllib import request
from urllib.error import HTTPError, URLError


@dataclass(slots=True)
class LLMConfig:
    enabled: bool = False
    provider: str = "openai-compatible"
    model: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    timeout_sec: int = 120
    temperature: float = 0.2
    max_tokens: int = 1600
    context_window_tokens: int = 8192
    cpu_threads: int | None = None
    debug: bool = False
    debug_max_chars: int = 1200


class LLMClient:
    def __init__(self, config: LLMConfig, debug_hook: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.config = config
        self.debug_hook = debug_hook

    @property
    def enabled(self) -> bool:
        return bool(self.config.enabled)

    def is_available(self) -> bool:
        return bool(self.config.enabled and self.config.base_url and self.config.model)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if not self.is_available():
            raise RuntimeError("LLM is not configured")

        base_url = str(self.config.base_url).rstrip("/")
        endpoint = f"{base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }

        if self.config.provider == "ollama-openai":
            options: dict[str, Any] = {
                "num_ctx": int(self.config.context_window_tokens),
            }
            if self.config.cpu_threads is not None:
                options["num_thread"] = int(self.config.cpu_threads)
            payload["options"] = options

        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._debug(
            "llm_request",
            {
                "provider": self.config.provider,
                "model": self.config.model,
                "endpoint": endpoint,
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
                "system_prompt": self._clip(system_prompt),
                "user_prompt": self._clip(user_prompt),
            },
        )
        req = request.Request(
            endpoint,
            data=raw,
            method="POST",
            headers={
                "Content-Type": "application/json",
                **self._auth_header(),
            },
        )

        try:
            with request.urlopen(req, timeout=max(5, int(self.config.timeout_sec))) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore") if exc.fp else ""
            self._debug("llm_error", {"kind": "http", "status": exc.code, "details": self._clip(details)})
            raise RuntimeError(f"LLM HTTP error {exc.code}: {details}") from exc
        except URLError as exc:
            self._debug("llm_error", {"kind": "connection", "reason": str(exc.reason)})
            raise RuntimeError(f"LLM connection error: {exc.reason}") from exc

        data = json.loads(body)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("LLM response has no choices")
        message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("LLM response has empty content")
        self._debug("llm_response", {"content": self._clip(content)})
        return content.strip()

    def _auth_header(self) -> dict[str, str]:
        env_name = (self.config.api_key_env or "").strip()
        if not env_name:
            return {}
        token = os.getenv(env_name, "").strip()
        if not token:
            return {}
        return {"Authorization": f"Bearer {token}"}

    def _clip(self, text: str) -> str:
        limit = max(120, int(self.config.debug_max_chars))
        clean = text.strip()
        return clean if len(clean) <= limit else clean[:limit] + "..."

    def _debug(self, event: str, payload: dict[str, Any]) -> None:
        if not self.config.debug:
            return
        if self.debug_hook is None:
            return
        self.debug_hook(event, payload)
