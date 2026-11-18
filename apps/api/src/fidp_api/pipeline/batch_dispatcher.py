# File: apps/api/src/fidp_api/pipeline/batch_dispatcher.py
"""Provider Batch API dispatcher (OpenAI /v1/batches, Anthropic /v1/messages/batches, Google)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from fidp_api.providers.base import ProviderCallError
from fidp_api.providers.openai_compatible import to_openai_strict_json_schema
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.registry import EXTRACTION_MODELS
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import TokenUsage
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import BaseModel, SecretStr

from ..settings import get_settings


def _ensure_sovereign_url(url: str) -> None:
    if not get_settings().is_endpoint_allowed(url):
        raise ProviderCallError(
            ProviderErrorKind.AUTH,
            f"Sovereign mode blocked outbound request to unallowlisted host: {url}",
        )


@dataclass
class BatchRequestItem:
    custom_id: str  # "{document_id}|{run_id}"
    document_id: str
    run_id: str
    document_type: DocumentType
    system_prompt: str
    user_prompt: str
    json_schema: dict[str, Any]


@dataclass
class BatchPollResult:
    status: Literal["in_progress", "completed", "failed"]
    results_by_custom_id: dict[str, str] = field(default_factory=dict)
    usage_by_custom_id: dict[str, TokenUsage] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    raw_output: bytes | None = None


def parse_batch_payload(
    raw_text: str, doc_type: DocumentType
) -> tuple[BaseModel, dict[str, list[str]], dict[str, float]]:
    """Parse and validate raw JSON from a batch item against the strict doctype model."""
    parsed_data = json.loads(raw_text)
    raw_evidence: dict[str, Any] = {}
    raw_confidence: dict[str, Any] = {}
    target_data: Any = parsed_data

    if isinstance(parsed_data, dict):
        if "extraction" in parsed_data and isinstance(parsed_data["extraction"], dict):
            target_data = parsed_data["extraction"]
            if isinstance(parsed_data.get("evidence"), dict):
                raw_evidence = parsed_data["evidence"]
            if isinstance(parsed_data.get("self_confidence"), dict):
                raw_confidence = parsed_data["self_confidence"]
        else:
            target_data = dict(parsed_data)
            if "evidence" in target_data:
                raw_evidence = target_data.pop("evidence")
            if "self_confidence" in target_data:
                raw_confidence = target_data.pop("self_confidence")

    model_cls = EXTRACTION_MODELS[doc_type]
    validated = model_cls.model_validate(target_data)

    clean_evidence: dict[str, list[str]] = {}
    if isinstance(raw_evidence, dict):
        for ptr, lines in raw_evidence.items():
            if isinstance(lines, list):
                clean_evidence[str(ptr)] = [str(x) for x in lines]
            elif isinstance(lines, str):
                clean_evidence[str(ptr)] = [lines]

    clean_conf: dict[str, float] = {}
    if isinstance(raw_confidence, dict):
        for ptr, score in raw_confidence.items():
            if isinstance(score, int | float):
                clean_conf[str(ptr)] = float(score)

    return validated, clean_evidence, clean_conf


class BatchProviderClient(ABC):
    provider: LlmProvider

    @abstractmethod
    def build_manifest_bytes(self, items: list[BatchRequestItem], selection: LlmSelection) -> bytes:
        """Build provider-specific JSONL/JSON batch request payload."""

    @abstractmethod
    def submit_batch(
        self, items: list[BatchRequestItem], selection: LlmSelection, api_key: SecretStr | None
    ) -> str:
        """Submit batch to provider API and return external provider_batch_id."""

    @abstractmethod
    def poll_batch(
        self, provider_batch_id: str, selection: LlmSelection, api_key: SecretStr | None
    ) -> BatchPollResult:
        """Poll external provider_batch_id status and unpack completed items."""


class OpenAIBatchClient(BatchProviderClient):
    provider = LlmProvider.OPENAI

    def __init__(self, timeout_s: float = 60.0) -> None:
        self.timeout_s = timeout_s

    def _base_url(self, selection: LlmSelection) -> str:
        return (selection.base_url or "https://api.openai.com/v1").rstrip("/")

    def _headers(self, api_key: SecretStr | None) -> dict[str, str]:
        if not api_key:
            raise ProviderCallError(
                ProviderErrorKind.AUTH, "OpenAI API key required for batch mode."
            )
        return {"Authorization": f"Bearer {api_key.get_secret_value()}"}

    def build_manifest_bytes(self, items: list[BatchRequestItem], selection: LlmSelection) -> bytes:
        lines: list[str] = []
        for item in items:
            strict_schema = to_openai_strict_json_schema(item.json_schema)
            body: dict[str, Any] = {
                "model": selection.model,
                "messages": [
                    {"role": "system", "content": item.system_prompt},
                    {"role": "user", "content": item.user_prompt},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "extraction_schema",
                        "strict": True,
                        "schema": strict_schema,
                    },
                },
            }
            if selection.temperature is not None and selection.temperature >= 0.0:
                body["temperature"] = selection.temperature
            if selection.max_output_tokens:
                body["max_tokens"] = selection.max_output_tokens
            lines.append(
                json.dumps(
                    {
                        "custom_id": item.custom_id,
                        "method": "POST",
                        "url": "/v1/chat/completions",
                        "body": body,
                    }
                )
            )
        return ("\n".join(lines) + "\n").encode("utf-8")

    def submit_batch(
        self, items: list[BatchRequestItem], selection: LlmSelection, api_key: SecretStr | None
    ) -> str:
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        headers = self._headers(api_key)
        manifest_bytes = self.build_manifest_bytes(items, selection)

        with httpx.Client(timeout=self.timeout_s) as client:
            file_res = client.post(
                f"{base_url}/files",
                headers=headers,
                data={"purpose": "batch"},
                files={"file": ("batch_input.jsonl", manifest_bytes, "application/jsonl")},
            )
            if file_res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"OpenAI file upload failed ({file_res.status_code}): {file_res.text}",
                )
            input_file_id = file_res.json()["id"]

            batch_res = client.post(
                f"{base_url}/batches",
                headers={**headers, "Content-Type": "application/json"},
                json={
                    "input_file_id": input_file_id,
                    "endpoint": "/v1/chat/completions",
                    "completion_window": "24h",
                },
            )
            if batch_res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"OpenAI batch creation failed ({batch_res.status_code}): {batch_res.text}",
                )
            return str(batch_res.json()["id"])

    def poll_batch(
        self, provider_batch_id: str, selection: LlmSelection, api_key: SecretStr | None
    ) -> BatchPollResult:
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        headers = self._headers(api_key)

        with httpx.Client(timeout=self.timeout_s) as client:
            res = client.get(f"{base_url}/batches/{provider_batch_id}", headers=headers)
            if res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"OpenAI batch status check failed ({res.status_code}): {res.text}",
                )
            data = res.json()
            status = data.get("status", "")
            if status in ("validating", "in_progress", "finalizing"):
                return BatchPollResult(status="in_progress")
            if status != "completed":
                return BatchPollResult(
                    status="failed",
                    errors={"_batch": f"Provider batch ended with status: {status}"},
                )

            output_file_id = data.get("output_file_id")
            if not output_file_id:
                return BatchPollResult(status="completed")

            out_res = client.get(f"{base_url}/files/{output_file_id}/content", headers=headers)
            if out_res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"OpenAI batch output download failed ({out_res.status_code}): {out_res.text}",
                )

        results: dict[str, str] = {}
        usage_map: dict[str, TokenUsage] = {}
        errors: dict[str, str] = {}
        for line in out_res.text.splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = str(rec.get("custom_id", ""))
            if rec.get("error"):
                errors[cid] = json.dumps(rec["error"])
                continue
            resp_body = (rec.get("response") or {}).get("body") or {}
            choices = resp_body.get("choices") or []
            if choices:
                results[cid] = str(choices[0].get("message", {}).get("content", "") or "")
            u = resp_body.get("usage") or {}
            usage_map[cid] = TokenUsage(
                input_tokens=int(u.get("prompt_tokens", 0) or 0),
                output_tokens=int(u.get("completion_tokens", 0) or 0),
                cached_input_tokens=int(
                    (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                ),
            )

        return BatchPollResult(
            status="completed",
            results_by_custom_id=results,
            usage_by_custom_id=usage_map,
            errors=errors,
            raw_output=out_res.content,
        )


class AnthropicBatchClient(BatchProviderClient):
    provider = LlmProvider.ANTHROPIC

    def __init__(self, timeout_s: float = 60.0) -> None:
        self.timeout_s = timeout_s

    def _base_url(self, selection: LlmSelection) -> str:
        return (selection.base_url or "https://api.anthropic.com/v1").rstrip("/")

    def _headers(self, api_key: SecretStr | None) -> dict[str, str]:
        if not api_key:
            raise ProviderCallError(
                ProviderErrorKind.AUTH, "Anthropic API key required for batch mode."
            )
        return {
            "x-api-key": api_key.get_secret_value(),
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

    def build_manifest_bytes(self, items: list[BatchRequestItem], selection: LlmSelection) -> bytes:
        requests = [
            {
                "custom_id": item.custom_id,
                "params": {
                    "model": selection.model,
                    "max_tokens": selection.max_output_tokens or 4096,
                    "system": item.system_prompt,
                    "messages": [{"role": "user", "content": item.user_prompt}],
                },
            }
            for item in items
        ]
        return json.dumps({"requests": requests}).encode("utf-8")

    def submit_batch(
        self, items: list[BatchRequestItem], selection: LlmSelection, api_key: SecretStr | None
    ) -> str:
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        headers = self._headers(api_key)
        body = self.build_manifest_bytes(items, selection)
        with httpx.Client(timeout=self.timeout_s) as client:
            res = client.post(f"{base_url}/messages/batches", headers=headers, content=body)
            if res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"Anthropic batch submit failed ({res.status_code}): {res.text}",
                )
            return str(res.json()["id"])

    def poll_batch(
        self, provider_batch_id: str, selection: LlmSelection, api_key: SecretStr | None
    ) -> BatchPollResult:
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        headers = self._headers(api_key)
        with httpx.Client(timeout=self.timeout_s) as client:
            res = client.get(f"{base_url}/messages/batches/{provider_batch_id}", headers=headers)
            if res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"Anthropic batch poll failed ({res.status_code}): {res.text}",
                )
            data = res.json()
            if data.get("processing_status") != "ended":
                return BatchPollResult(status="in_progress")
            results_url = data.get("results_url")
            if not results_url:
                return BatchPollResult(status="completed")
            _ensure_sovereign_url(str(results_url))
            out_res = client.get(results_url, headers=headers)
            if out_res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"Anthropic batch download failed ({out_res.status_code}): {out_res.text}",
                )

        results: dict[str, str] = {}
        usage_map: dict[str, TokenUsage] = {}
        errors: dict[str, str] = {}
        for line in out_res.text.splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = str(rec.get("custom_id", ""))
            result_obj = rec.get("result") or {}
            if result_obj.get("type") != "succeeded":
                errors[cid] = json.dumps(result_obj)
                continue
            msg = result_obj.get("message") or {}
            text_blocks = [
                c.get("text", "") for c in msg.get("content", []) if c.get("type") == "text"
            ]
            results[cid] = "\n".join(text_blocks)
            u = msg.get("usage") or {}
            usage_map[cid] = TokenUsage(
                input_tokens=int(u.get("input_tokens", 0) or 0),
                output_tokens=int(u.get("output_tokens", 0) or 0),
                cached_input_tokens=int(u.get("cache_read_input_tokens", 0) or 0),
            )

        return BatchPollResult(
            status="completed",
            results_by_custom_id=results,
            usage_by_custom_id=usage_map,
            errors=errors,
            raw_output=out_res.content,
        )


class GoogleBatchClient(BatchProviderClient):
    provider = LlmProvider.GOOGLE

    def __init__(self, timeout_s: float = 60.0) -> None:
        self.timeout_s = timeout_s

    def _base_url(self, selection: LlmSelection) -> str:
        return (selection.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip(
            "/"
        )

    def build_manifest_bytes(self, items: list[BatchRequestItem], selection: LlmSelection) -> bytes:
        requests = [
            {
                "metadata": {"custom_id": item.custom_id},
                "request": {
                    "systemInstruction": {"parts": [{"text": item.system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": item.user_prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
            }
            for item in items
        ]
        return json.dumps({"batch": {"inputConfig": {"requests": {"requests": requests}}}}).encode(
            "utf-8"
        )

    def submit_batch(
        self, items: list[BatchRequestItem], selection: LlmSelection, api_key: SecretStr | None
    ) -> str:
        if not api_key:
            raise ProviderCallError(
                ProviderErrorKind.AUTH, "Google Gemini API key required for batch mode."
            )
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        body = self.build_manifest_bytes(items, selection)
        with httpx.Client(timeout=self.timeout_s) as client:
            res = client.post(
                f"{base_url}/models/{selection.model}:batchGenerateContent",
                params={"key": api_key.get_secret_value()},
                headers={"Content-Type": "application/json"},
                content=body,
            )
            if res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"Google batch submit failed ({res.status_code}): {res.text}",
                )
            return str(res.json()["name"])

    def poll_batch(
        self, provider_batch_id: str, selection: LlmSelection, api_key: SecretStr | None
    ) -> BatchPollResult:
        if not api_key:
            raise ProviderCallError(
                ProviderErrorKind.AUTH, "Google Gemini API key required for batch mode."
            )
        base_url = self._base_url(selection)
        _ensure_sovereign_url(base_url)
        with httpx.Client(timeout=self.timeout_s) as client:
            res = client.get(
                f"{base_url}/{provider_batch_id}",
                params={"key": api_key.get_secret_value()},
            )
            if res.status_code >= 400:
                raise ProviderCallError(
                    ProviderErrorKind.UNAVAILABLE,
                    f"Google batch poll failed ({res.status_code}): {res.text}",
                )
            data = res.json()

        if not data.get("done", False):
            return BatchPollResult(status="in_progress")
        if data.get("error"):
            return BatchPollResult(status="failed", errors={"_batch": json.dumps(data["error"])})

        results: dict[str, str] = {}
        usage_map: dict[str, TokenUsage] = {}
        errors: dict[str, str] = {}
        inlined = ((data.get("response") or {}).get("inlinedResponses") or {}).get(
            "inlinedResponses"
        ) or []
        for item in inlined:
            cid = str((item.get("metadata") or {}).get("custom_id", ""))
            if item.get("error"):
                errors[cid] = json.dumps(item["error"])
                continue
            resp = item.get("response") or {}
            cands = resp.get("candidates") or []
            if cands:
                parts = (cands[0].get("content") or {}).get("parts") or []
                results[cid] = "".join(p.get("text", "") for p in parts)
            u = resp.get("usageMetadata") or {}
            usage_map[cid] = TokenUsage(
                input_tokens=int(u.get("promptTokenCount", 0) or 0),
                output_tokens=int(u.get("candidatesTokenCount", 0) or 0),
            )

        return BatchPollResult(
            status="completed",
            results_by_custom_id=results,
            usage_by_custom_id=usage_map,
            errors=errors,
            raw_output=json.dumps(data).encode("utf-8"),
        )


def get_batch_client(provider: LlmProvider) -> BatchProviderClient:
    if provider == LlmProvider.OPENAI:
        return OpenAIBatchClient()
    if provider == LlmProvider.ANTHROPIC:
        return AnthropicBatchClient()
    if provider == LlmProvider.GOOGLE:
        return GoogleBatchClient()
    raise ProviderCallError(
        ProviderErrorKind.BAD_REQUEST,
        f"Batch API is not supported for provider '{provider.value}'.",
    )
