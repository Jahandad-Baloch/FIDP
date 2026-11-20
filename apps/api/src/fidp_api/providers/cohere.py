# File: apps/api/src/fidp_api/providers/cohere.py
"""Native Cohere v2 Chat adapter supporting Command A/R models, reasoning budgets, and VPC endpoints."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import LlmRequest, LlmResponse, TokenUsage
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import SecretStr

from ..settings import get_settings
from .base import LlmProviderAdapter, ProviderCallError

_EFFORT_BUDGET_MAP = {
    "low": 1024,
    "medium": 2048,
    "high": 4096,
    "xhigh": 8192,
    "max": 16384,
}

_COHERE_SUPPORTED_FORMATS = frozenset({"date-time", "uuid", "date", "time"})
_COHERE_UNSUPPORTED_KEYS = frozenset(
    {
        "default",
        "title",
        "examples",
        "$schema",
        "oneOf",
        "not",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minLength",
        "maxLength",
    }
)
_JSON_SCHEMA_COMPATIBLE_PREFIXES = (
    "command-a-03-2025",
    "command-a-plus",
    "command-r-plus",
    "command-r-08-2024",
    "command-r",
)


def _supports_cohere_json_schema(model: str) -> bool:
    m = model.lower()
    if "reasoning" in m or "r7b" in m or "translate" in m:
        return False
    return any(m.startswith(p) for p in _JSON_SCHEMA_COMPATIBLE_PREFIXES)


def _to_cohere_json_schema(raw_schema: dict[str, Any]) -> dict[str, Any]:
    """Transform a Pydantic JSON schema into Cohere Structured Outputs compliant JSON Schema."""
    schema_copy: dict[str, Any] = json.loads(json.dumps(raw_schema))
    defs = schema_copy.pop("$defs", {}) or schema_copy.pop("definitions", {}) or {}

    def _resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        if not isinstance(node, dict):
            return node

        # Unwrap single-item allOf wrappers emitted around $ref by Pydantic
        if "allOf" in node and isinstance(node["allOf"], list) and len(node["allOf"]) == 1:
            merged_all = dict(node)
            inner = merged_all.pop("allOf")[0]
            if isinstance(inner, dict):
                merged_all = {**inner, **merged_all}
            return _resolve(merged_all)

        if "$ref" in node and isinstance(node["$ref"], str):
            ref_name = node["$ref"].split("/")[-1]
            if ref_name in defs:
                merged = json.loads(json.dumps(defs[ref_name]))
                for k, v in node.items():
                    if k != "$ref":
                        merged[k] = v
                return _resolve(merged)

        cleaned: dict[str, Any] = {}
        for k, v in node.items():
            if k in _COHERE_UNSUPPORTED_KEYS or k == "allOf":
                continue
            if k == "format":
                if isinstance(v, str) and v in _COHERE_SUPPORTED_FORMATS:
                    cleaned[k] = v
                continue
            if k == "pattern" and isinstance(v, str):
                # Strip leading/trailing anchors; drop if lookarounds or inner anchors exist
                if "?=" in v or "?!" in v:
                    continue
                stripped = v.removeprefix("^").removesuffix("$")
                if "^" in stripped or "$" in stripped or not stripped:
                    continue
                cleaned[k] = stripped
                continue
            cleaned[k] = _resolve(v)

        props = cleaned.get("properties")
        if isinstance(props, dict) and props:
            cleaned["required"] = list(props.keys())
            cleaned["additionalProperties"] = False

        return cleaned

    resolved = _resolve(schema_copy)
    if isinstance(resolved, dict):
        if "type" not in resolved:
            resolved["type"] = "object"
        return resolved
    return schema_copy


class CohereAdapter(LlmProviderAdapter):
    provider = LlmProvider.COHERE

    def __init__(self, timeout_s: float = 90.0) -> None:
        self.timeout_s = timeout_s

    def complete(
        self,
        request: LlmRequest,
        selection: LlmSelection,
        api_key: SecretStr | None,
    ) -> LlmResponse:
        default_url = os.environ.get("COHERE_BASE_URL", "https://api.cohere.com/v2")
        base_url = (selection.base_url or default_url).rstrip("/")
        endpoint = f"{base_url}/chat" if not base_url.endswith("/chat") else base_url

        if not get_settings().is_endpoint_allowed(endpoint):
            raise ProviderCallError(
                ProviderErrorKind.AUTH,
                f"Sovereign mode blocked outbound request to unallowlisted host: {endpoint}",
            )

        if not api_key and base_url == "https://api.cohere.com/v2":
            raise ProviderCallError(
                ProviderErrorKind.AUTH,
                "No active Cohere API key configured. Add a Cohere credential in Settings > Credentials Vault.",
            )

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-Client-Name": "fidp",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key.get_secret_value()}"

        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.prompt})

        payload: dict[str, Any] = {
            "stream": False,
            "model": selection.model,
            "messages": messages,
        }

        # Structured output via Cohere ResponseFormatV2
        # use json_schema only on compatible model
        use_thinking = "thinking" in payload and payload["thinking"].get("type") == "enabled"
        if (
            request.json_schema
            and _supports_cohere_json_schema(selection.model)
            and not use_thinking
        ):
            payload["response_format"] = {
                "type": "json_object",
                "json_schema": _to_cohere_json_schema(request.json_schema),
            }
        else:
            payload["response_format"] = {"type": "json_object"}

        if selection.max_output_tokens:
            payload["max_tokens"] = selection.max_output_tokens

        # Reasoning / thinking configuration per Cohere v2 Thinking contract (token_budget)
        is_reasoning_model = "reasoning" in selection.model.lower()
        if selection.thinking_budget is not None and selection.thinking_budget > 0:
            payload["thinking"] = {
                "type": "enabled",
                "token_budget": selection.thinking_budget,
            }
        elif selection.reasoning_effort == "none" and is_reasoning_model:
            payload["thinking"] = {"type": "disabled"}
        elif selection.reasoning_effort and selection.reasoning_effort != "none":
            payload["thinking"] = {
                "type": "enabled",
                "token_budget": _EFFORT_BUDGET_MAP.get(selection.reasoning_effort, 4096),
            }

        if (
            selection.temperature is not None
            and selection.temperature >= 0.0
            and not is_reasoning_model
        ):
            payload["temperature"] = selection.temperature

        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                res = client.post(endpoint, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderCallError(ProviderErrorKind.TIMEOUT, "Cohere API timed out") from exc
        except httpx.RequestError as exc:
            raise ProviderCallError(
                ProviderErrorKind.UNAVAILABLE, f"Cohere network error: {exc}"
            ) from exc

        latency_ms = int((time.perf_counter() - t0) * 1000)
        if res.status_code != 200:
            self._handle_http_error(res)

        data = res.json()
        message = data.get("message") or {}
        content_blocks = message.get("content") or []

        text_parts: list[str] = []
        thinking_parts: list[str] = []
        for block in content_blocks:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text" and block.get("text"):
                text_parts.append(str(block["text"]))
            elif btype == "thinking" and block.get("thinking"):
                thinking_parts.append(str(block["thinking"]))

        raw_content = "\n".join(text_parts).strip()
        reasoning_text = "\n".join(thinking_parts).strip() or None

        parsed_json: dict[str, Any] | None = None
        if raw_content:
            try:
                parsed_json = json.loads(raw_content)
            except Exception:
                parsed_json = None

        usage_data = data.get("usage") or {}
        tokens = usage_data.get("tokens") or usage_data.get("billed_units") or {}
        usage = TokenUsage(
            input_tokens=int(tokens.get("input_tokens", 0) or 0),
            output_tokens=int(tokens.get("output_tokens", 0) or 0),
            cached_input_tokens=int(usage_data.get("cached_tokens", 0) or 0),
        )

        return LlmResponse(
            content=raw_content,
            parsed=parsed_json,
            reasoning=reasoning_text,
            usage=usage,
            latency_ms=latency_ms,
            finish_reason=data.get("finish_reason"),
        )

    def _handle_http_error(self, res: httpx.Response) -> None:
        status_code = res.status_code
        try:
            body = res.json()
            err_msg = str(body.get("message") or res.text)
        except Exception:
            err_msg = res.text

        if status_code in (401, 403):
            raise ProviderCallError(ProviderErrorKind.AUTH, f"Cohere unauthorized: {err_msg}")
        if status_code == 429:
            raise ProviderCallError(ProviderErrorKind.RATE_LIMIT, f"Cohere rate limited: {err_msg}")
        if status_code == 498:
            raise ProviderCallError(
                ProviderErrorKind.REFUSAL, f"Cohere token policy refusal: {err_msg}"
            )
        if status_code in (400, 422):
            if "context" in err_msg.lower() or (
                "token" in err_msg.lower() and "limit" in err_msg.lower()
            ):
                raise ProviderCallError(
                    ProviderErrorKind.CONTEXT_LENGTH, f"Cohere context exceeded: {err_msg}"
                )
            raise ProviderCallError(ProviderErrorKind.BAD_REQUEST, f"Cohere bad request: {err_msg}")
        if status_code >= 500:
            raise ProviderCallError(
                ProviderErrorKind.UNAVAILABLE, f"Cohere server error ({status_code}): {err_msg}"
            )
        raise ProviderCallError(
            ProviderErrorKind.UNAVAILABLE, f"Cohere HTTP {status_code}: {err_msg}"
        )

    def classify_error(self, exc: Exception) -> ProviderErrorKind:
        if isinstance(exc, ProviderCallError):
            return exc.kind
        if isinstance(exc, httpx.TimeoutException):
            return ProviderErrorKind.TIMEOUT
        return ProviderErrorKind.UNAVAILABLE
