# File: apps/api/tests/test_cohere_sovereign.py
"""Tests for native Cohere v2 adapter and Sovereign AI mode guardrails."""

import json

import httpx
import pytest
from fidp_api.providers.base import ProviderCallError
from fidp_api.providers.cohere import CohereAdapter
from fidp_api.settings import AppSettings, get_settings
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
    sel = LlmSelection(
        provider=LlmProvider.COHERE,
        model="command-a-reasoning-08-2025",
        thinking_budget=2048,
    )
    req = LlmRequest(
        model="command-a-reasoning-08-2025",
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

    resp = adapter.complete(req, sel, SecretStr("co-test-key-1234"))
    assert captured["url"] == "https://api.cohere.com/v2/chat"
    assert captured["auth"] == "Bearer co-test-key-1234"
    assert captured["client"] == "fidp"

    sent_body = captured["body"]
    assert isinstance(sent_body, dict)
    assert sent_body["response_format"]["type"] == "json_object"
    assert "$defs" not in sent_body["response_format"]["json_schema"]
    assert sent_body["thinking"] == {"type": "enabled", "token_budget": 2048}

    assert resp.parsed == {"vendor_name": "Maple Supply Ltd"}
    assert resp.reasoning == "Checked invoice totals."
    assert resp.usage.input_tokens == 120
    assert resp.usage.output_tokens == 18
    assert resp.usage.cached_input_tokens == 10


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
