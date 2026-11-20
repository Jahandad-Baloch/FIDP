# File: apps/api/tests/test_cohere_sovereign.py
"""Tests for native Cohere v2 adapter and Sovereign AI mode guardrails."""

import json

import httpx
import pytest
from fidp_api.providers.base import ProviderCallError
from fidp_api.providers.cohere import CohereAdapter, _to_cohere_json_schema
from fidp_api.settings import AppSettings, get_settings
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.doctypes.invoice import InvoiceExtraction
from fidp_contracts.llm import LlmRequest
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import SecretStr


def test_cohere_adapter_v2_chat_request_and_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["client"] = request.headers.get("X-Client-Name")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "cohere-msg-1",
                "finish_reason": "COMPLETE",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "Checked invoice totals."},
                        {"type": "text", "text": '{"vendor_name": "Maple Supply Ltd"}'},
                    ],
                },
                "usage": {
                    "billed_units": {"input_tokens": 50, "output_tokens": 12},
                    "tokens": {"input_tokens": 120, "output_tokens": 18},
                    "cached_tokens": 10,
                },
            },
        )

    transport = httpx.MockTransport(handler)
    orig_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", client_factory)

    adapter = CohereAdapter()
    req = LlmRequest(
        model="command-a-03-2025",
        system_prompt="Extract invoice JSON.",
        prompt="Invoice from Maple Supply Ltd",
        json_schema={
            "type": "object",
            "$defs": {"Item": {"type": "object", "properties": {"desc": {"type": "string"}}}},
            "properties": {
                "vendor_name": {"type": "string", "default": None},
                "items": {"type": "array", "items": {"$ref": "#/$defs/Item"}},
            },
        },
    )

    # 1. Structured Outputs mode (json_schema without thinking)
    sel = LlmSelection(provider=LlmProvider.COHERE, model="command-a-03-2025")
    resp = adapter.complete(req, sel, SecretStr("co-test-key-1234"))
    assert captured["url"] == "https://api.cohere.com/v2/chat"
    assert captured["auth"] == "Bearer co-test-key-1234"
    assert captured["client"] == "fidp"

    sent_body = captured["body"]
    assert isinstance(sent_body, dict)
    assert sent_body["response_format"]["type"] == "json_object"
    assert "$defs" not in sent_body["response_format"]["json_schema"]
    assert resp.parsed == {"vendor_name": "Maple Supply Ltd"}
    assert resp.usage.input_tokens == 120
    assert resp.usage.output_tokens == 18
    assert resp.usage.cached_input_tokens == 10

    # 2. Reasoning mode (thinking enabled -> falls back cleanly to {"type": "json_object"})
    reasoning_sel = LlmSelection(
        provider=LlmProvider.COHERE,
        model="command-a-reasoning-08-2025",
        thinking_budget=2048,
    )
    reasoning_resp = adapter.complete(req, reasoning_sel, SecretStr("co-test-key-1234"))
    reasoning_body = captured["body"]
    assert isinstance(reasoning_body, dict)
    assert reasoning_body["thinking"] == {"type": "enabled", "token_budget": 2048}
    assert reasoning_body["response_format"] == {"type": "json_object"}
    assert reasoning_resp.reasoning == "Checked invoice totals."


def test_sovereign_mode_requires_token_auth_and_blocks_external_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="FIDP_AUTH_MODE"):
        AppSettings(sovereign_mode=True, auth_mode="local")

    monkeypatch.setenv("FIDP_SOVEREIGN_MODE", "true")
    monkeypatch.setenv("FIDP_AUTH_MODE", "token")
    monkeypatch.setenv("FIDP_JWT_SECRET", "prod-jwt-secret-must-be-strong-0001")
    monkeypatch.setenv("FIDP_MASTER_KEY", "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v=")
    monkeypatch.setenv("FIDP_ALLOWED_LLM_HOSTS", "localhost,vllm.canada-central.internal")
    get_settings.cache_clear()

    try:
        s = get_settings()
        assert s.is_endpoint_allowed("http://localhost:11434/v1/chat/completions") is True
        assert s.is_endpoint_allowed("https://vllm.canada-central.internal/v2/chat") is True
        assert s.is_endpoint_allowed("https://api.cohere.com/v2/chat") is False

        adapter = CohereAdapter()
        with pytest.raises(ProviderCallError, match="Sovereign mode blocked"):
            adapter.complete(
                LlmRequest(model="command-a-03-2025", prompt="test"),
                LlmSelection(provider=LlmProvider.COHERE, model="command-a-03-2025"),
                SecretStr("co-test-key"),
            )
    finally:
        get_settings.cache_clear()


def test_cohere_schema_enforces_non_empty_required_on_all_objects() -> None:
    def _assert_objects_have_required(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                _assert_objects_have_required(item)
        elif isinstance(node, dict):
            if node.get("type") == "object":
                req = node.get("required")
                assert isinstance(req, list) and len(req) > 0
                assert node.get("additionalProperties") is False
            for val in node.values():
                _assert_objects_have_required(val)

    for model_cls in (BankStatementExtraction, InvoiceExtraction):
        schema = _to_cohere_json_schema(model_cls.model_json_schema())
        _assert_objects_have_required(schema)
