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

from ..settings import get_settings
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

        if not get_settings().is_endpoint_allowed(endpoint):
            raise ProviderCallError(
                ProviderErrorKind.AUTH,
                f"Sovereign mode blocked outbound request to unallowlisted host: {endpoint}",
            )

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
            strict_schema = to_openai_strict_json_schema(request.json_schema)
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "extraction_schema",
                    "strict": True,
                    "schema": strict_schema,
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
        raw_content = ""
        finish_reason = None
        reasoning_text = None
        parsed_json: dict[str, Any] | None = None

        # 5. Parse 'output' array response structure (e.g. Nemotron, OpenRouter)
        if "output" in data and isinstance(data["output"], list):
            for item in data["output"]:
                item_type = item.get("type")
                if item_type == "reasoning":
                    for c in item.get("content", []):
                        if c.get("text"):
                            reasoning_text = c["text"]
                elif item_type in ("message", "output_text") or item.get("role") == "assistant":
                    finish_reason = item.get("status")
                    for c in item.get("content", []):
                        if c.get("text"):
                            raw_content = c["text"]
                        if c.get("parsed"):
                            parsed_json = c["parsed"]

        # 6. Parse standard OpenAI 'choices' response structure
        elif "choices" in data and isinstance(data["choices"], list) and len(data["choices"]) > 0:
            choice = data["choices"][0]
            msg = choice.get("message", {})
            raw_content = msg.get("content", "") or ""
            finish_reason = choice.get("finish_reason")
            reasoning_text = (
                msg.get("reasoning") or msg.get("reasoning_content") or choice.get("reasoning")
            )

        # 7. Extract in-band <think>...</think> tags if reasoning was embedded in text
        cleaned_content = raw_content
        think_match = re.search(r"<think>(.*?)</think>", raw_content, flags=re.DOTALL)
        if think_match:
            extracted_think = think_match.group(1).strip()
            if not reasoning_text:
                reasoning_text = extracted_think
            cleaned_content = re.sub(
                r"<think>.*?</think>", "", raw_content, flags=re.DOTALL
            ).strip()

        if "<think>" in cleaned_content and "</think>" not in cleaned_content:
            parts = cleaned_content.split("<think>", 1)
            if not reasoning_text:
                reasoning_text = parts[1].strip()
            cleaned_content = parts[0].strip()

        # Parse JSON if not already provided in response
        if parsed_json is None:
            try:
                parsed_json = json.loads(cleaned_content)
            except Exception:
                parsed_json = None

        # 8. Token usage, reasoning tokens & direct reported cost
        usage_data = data.get("usage", {})
        completion_details = (
            usage_data.get("completion_tokens_details")
            or usage_data.get("output_tokens_details")
            or {}
        )
        prompt_details = (
            usage_data.get("prompt_tokens_details") or usage_data.get("input_tokens_details") or {}
        )

        reasoning_tokens = (
            completion_details.get("reasoning_tokens")
            or usage_data.get("output_tokens_details", {}).get("reasoning_tokens", 0)
            or 0
        )

        cost_val = usage_data.get("cost")
        cost_usd = float(cost_val) if cost_val is not None else None

        usage = TokenUsage(
            input_tokens=usage_data.get("input_tokens") or usage_data.get("prompt_tokens", 0),
            output_tokens=usage_data.get("output_tokens") or usage_data.get("completion_tokens", 0),
            cached_input_tokens=prompt_details.get("cached_tokens", 0),
            reasoning_tokens=reasoning_tokens,
        )

        return LlmResponse(
            content=cleaned_content,
            parsed=parsed_json,
            reasoning=reasoning_text,
            usage=usage,
            cost_usd=cost_usd,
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


def to_openai_strict_json_schema(raw_schema: dict[str, Any]) -> dict[str, Any]:
    """Recursively transform a Pydantic JSON schema into OpenAI Structured Outputs strict mode.

    OpenAI strict mode rules:
    1. Every object must have 'additionalProperties': False.
    2. Every object with 'properties' must have 'required' containing ALL keys in 'properties'.
    3. 'default' fields are strictly forbidden everywhere.
    4. Optional unions with null (e.g. anyOf with null) must be clean and not have defaults.
    """
    schema: dict[str, Any] = json.loads(json.dumps(raw_schema))

    def _clean_node(node: Any) -> None:
        if not isinstance(node, dict):
            return

        # 1. Remove 'default' key if present
        node.pop("default", None)

        # 2. Objects with properties: require all properties and disallow additional properties
        if "properties" in node and isinstance(node["properties"], dict):
            node["additionalProperties"] = False
            node["required"] = list(node["properties"].keys())
            for child in node["properties"].values():
                _clean_node(child)
        elif node.get("type") == "object":
            if not isinstance(node.get("additionalProperties"), bool):
                node["additionalProperties"] = False
            if "properties" not in node:
                node["properties"] = {}
                node["required"] = []

        # 3. Clean sub-definitions ($defs / definitions)
        for defs_key in ("$defs", "definitions"):
            if defs_key in node and isinstance(node[defs_key], dict):
                for def_schema in node[defs_key].values():
                    _clean_node(def_schema)

        # 4. Clean combinators (anyOf, allOf, oneOf)
        for comb in ("anyOf", "allOf", "oneOf"):
            if comb in node and isinstance(node[comb], list):
                # Simplify anyOf: [{"type": T}, {"type": "null"}] when applicable
                if comb == "anyOf" and len(node["anyOf"]) == 2:
                    types = [b.get("type") for b in node["anyOf"] if isinstance(b, dict)]
                    if "null" in types:
                        other = next(
                            (
                                b
                                for b in node["anyOf"]
                                if isinstance(b, dict) and b.get("type") != "null"
                            ),
                            None,
                        )
                        if (
                            other
                            and other.get("type")
                            and isinstance(other["type"], str)
                            and len(other) == 1
                        ):
                            node["type"] = [other["type"], "null"]
                            node.pop("anyOf", None)
                            return

                for branch in node.get(comb, []):
                    _clean_node(branch)

        # 5. Clean array items
        if "items" in node:
            if isinstance(node["items"], dict):
                _clean_node(node["items"])
            elif isinstance(node["items"], list):
                for it in node["items"]:
                    _clean_node(it)

    _clean_node(schema)
    return schema


class OpenAIAdapter(OpenAICompatibleAdapter):
    """Adapter for OpenAI routing gateway."""

    provider = LlmProvider.OPENAI


class OpenRouterAdapter(OpenAICompatibleAdapter):
    """Adapter for OpenRouter AI routing gateway."""

    provider = LlmProvider.OPENROUTER
