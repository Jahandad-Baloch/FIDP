# apps/api/src/fidp_api/providers/openai_compatible.py
"""Adapter for OpenAI and OpenAI-compatible endpoints (Ollama, vLLM, LM Studio, OpenRouter)."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import LlmRequest, LlmResponse, TokenUsage
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import SecretStr

from .base import LlmProviderAdapter, ProviderCallError

REASONING_MODEL_PREFIXES = ("o1", "o3", "o4", "deepseek-reasoner", "deepseek-r1")


class OpenAICompatibleAdapter(LlmProviderAdapter):
    provider = LlmProvider.OPENAI_COMPATIBLE

    def __init__(self, timeout_s: float = 90.0) -> None:
        self.timeout_s = timeout_s

    def complete(
        self,
        request: LlmRequest,
        selection: LlmSelection,
        api_key: SecretStr | None,
    ) -> LlmResponse:
        default_url = (
            os.environ.get("OPENROUTER_URL", "https://openrouter.ai/api/v1")
            if selection.provider == LlmProvider.OPENROUTER
            else "https://api.openai.com/v1"
        )
        base_url = (selection.base_url or default_url).rstrip("/")
        endpoint = f"{base_url}/chat/completions"

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key.get_secret_value()}"
        if selection.provider == LlmProvider.OPENROUTER:
            headers["HTTP-Referer"] = "https://github.com/organization/fidp"
            headers["X-Title"] = "FIDP Document Processor"

        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.prompt})

        payload: dict[str, Any] = {
            "model": selection.model,
            "messages": messages,
        }

        # 1. Reasoning Model & Temperature Handling
        model_name_lower = selection.model.lower()
        is_reasoning_model = bool(selection.reasoning_effort) or any(
            model_name_lower.startswith(p) for p in REASONING_MODEL_PREFIXES
        )

        # Reasoning models reject temperature != 1.0 or require omitting it
        if (
            not is_reasoning_model
            and selection.temperature is not None
            and selection.temperature >= 0.0
        ):
            payload["temperature"] = selection.temperature

        # 2. OpenAI / OpenRouter reasoning_effort
        if selection.reasoning_effort and selection.reasoning_effort != "none":
            payload["reasoning_effort"] = selection.reasoning_effort

        # 3. Thinking token budget (Anthropic / Gemini on OpenRouter)
        if selection.thinking_budget and selection.thinking_budget > 0:
            payload["thinking"] = {
                "type": "enabled",
                "budget_tokens": selection.thinking_budget,
            }

        # 4. Structured Outputs Configuration (JSON Schema vs JSON Object)
        if request.json_schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "extraction_schema",
                    "strict": True,
                    "schema": request.json_schema,
                },
            }
        else:
            payload["response_format"] = {"type": "json_object"}

        if selection.max_output_tokens:
            payload["max_tokens"] = selection.max_output_tokens

        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                res = client.post(endpoint, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderCallError(ProviderErrorKind.TIMEOUT, "Provider timed out") from exc
        except httpx.RequestError as exc:
            raise ProviderCallError(ProviderErrorKind.UNAVAILABLE, f"Network error: {exc}") from exc

        latency_ms = int((time.perf_counter() - t0) * 1000)

        if res.status_code != 200:
            self._handle_http_error(res)

        data = res.json()
        choice = data.get("choices", [{}])[0]
        msg = choice.get("message", {})
        raw_content = msg.get("content", "") or ""
        finish_reason = choice.get("finish_reason")

        # 5. Extract Thought / Reasoning traces
        reasoning_text = (
            msg.get("reasoning") or msg.get("reasoning_content") or choice.get("reasoning")
        )

        # Parse in-band <think>...</think> XML blocks (e.g. DeepSeek-R1, Ollama)
        cleaned_content = raw_content
        think_match = re.search(r"<think>(.*?)</think>", raw_content, flags=re.DOTALL)
        if think_match:
            extracted_think = think_match.group(1).strip()
            if not reasoning_text:
                reasoning_text = extracted_think
            cleaned_content = re.sub(
                r"<think>.*?</think>", "", raw_content, flags=re.DOTALL
            ).strip()

        # Handle truncated <think> blocks
        if "<think>" in cleaned_content and "</think>" not in cleaned_content:
            parts = cleaned_content.split("<think>", 1)
            if not reasoning_text:
                reasoning_text = parts[1].strip()
            cleaned_content = parts[0].strip()

        parsed_json: dict[str, Any] | None = None
        try:
            parsed_json = json.loads(cleaned_content)
        except Exception:
            parsed_json = None

        # 6. Parse Token Usage & Reasoning Tokens
        usage_data = data.get("usage", {})
        completion_details = (
            usage_data.get("completion_tokens_details")
            or usage_data.get("output_tokens_details")
            or {}
        )
        prompt_details = (
            usage_data.get("prompt_tokens_details") or usage_data.get("input_tokens_details") or {}
        )

        usage = TokenUsage(
            input_tokens=usage_data.get("prompt_tokens", 0),
            output_tokens=usage_data.get("completion_tokens", 0),
            cached_input_tokens=prompt_details.get("cached_tokens", 0),
            reasoning_tokens=completion_details.get("reasoning_tokens", 0),
        )

        return LlmResponse(
            content=cleaned_content,
            parsed=parsed_json,
            reasoning=reasoning_text,
            usage=usage,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )

    def _handle_http_error(self, res: httpx.Response) -> None:
        status = res.status_code
        try:
            body = res.json()
            err_msg = body.get("error", {}).get("message") or res.text
        except Exception:
            err_msg = res.text

        if status == 401:
            raise ProviderCallError(ProviderErrorKind.AUTH, f"Unauthorized: {err_msg}")
        elif status == 429:
            raise ProviderCallError(ProviderErrorKind.RATE_LIMIT, f"Rate limited: {err_msg}")
        elif status in (400, 422):
            if "context_length" in err_msg.lower() or "maximum context" in err_msg.lower():
                raise ProviderCallError(
                    ProviderErrorKind.CONTEXT_LENGTH,
                    f"Context exceeded: {err_msg}",
                )
            raise ProviderCallError(ProviderErrorKind.BAD_REQUEST, f"Bad request: {err_msg}")
        elif status >= 500:
            raise ProviderCallError(ProviderErrorKind.UNAVAILABLE, f"Server error: {err_msg}")
        else:
            raise ProviderCallError(ProviderErrorKind.UNAVAILABLE, f"HTTP {status}: {err_msg}")

    def classify_error(self, exc: Exception) -> ProviderErrorKind:
        if isinstance(exc, ProviderCallError):
            return exc.kind
        if isinstance(exc, httpx.TimeoutException):
            return ProviderErrorKind.TIMEOUT
        return ProviderErrorKind.UNAVAILABLE


class OpenRouterAdapter(OpenAICompatibleAdapter):
    """Adapter for OpenRouter AI routing gateway."""

    provider = LlmProvider.OPENROUTER
