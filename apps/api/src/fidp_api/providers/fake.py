# File: apps/api/src/fidp_api/providers/fake.py
"""Deterministic fake LLM provider for fast, cost-free, zero-network tests."""

import json
from pathlib import Path
from typing import Any

from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import LlmRequest, LlmResponse, TokenUsage
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import SecretStr

from .base import LlmProviderAdapter, ProviderCallError


class FakeProvider(LlmProviderAdapter):
    """Deterministic mock provider that serves predefined responses or runs error injection."""

    provider = LlmProvider.OPENAI  # Default provider type

    def __init__(
        self,
        default_payload: dict[str, Any] | None = None,
        fixture_path: Path | str | None = None,
        simulated_latency_ms: int = 15,
        fail_times: int = 0,
        fail_error: ProviderErrorKind = ProviderErrorKind.UNAVAILABLE,
        corrupt_json_times: int = 0,
        provider: LlmProvider = LlmProvider.OPENAI,
    ) -> None:
        self.provider = provider
        self.simulated_latency_ms = simulated_latency_ms
        self.fail_times = fail_times
        self.fail_error = fail_error
        self.corrupt_json_times = corrupt_json_times
        self.call_count = 0

        if fixture_path is not None:
            path = Path(fixture_path)
            self.default_payload = json.loads(path.read_text(encoding="utf-8"))
        elif default_payload is not None:
            self.default_payload = default_payload
        else:
            self.default_payload = {
                "institution": "Mock National Bank",
                "account_number_masked": "***4455",
                "opening_balance": "1000.00",
                "closing_balance": "1250.00",
                "transactions": [
                    {
                        "date": "2023-04-01",
                        "description": "Payroll Deposit",
                        "withdrawal": None,
                        "deposit": "500.00",
                        "balance": "1500.00",
                    },
                    {
                        "date": "2023-04-02",
                        "description": "Grocery Store",
                        "withdrawal": "250.00",
                        "deposit": None,
                        "balance": "1250.00",
                    },
                ],
            }

    def complete(
        self, request: LlmRequest, selection: LlmSelection, api_key: SecretStr | None
    ) -> LlmResponse:
        self.call_count += 1

        # 1. Simulated transient failures
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ProviderCallError(self.fail_error, f"Simulated {self.fail_error.value} error")

        # 2. Simulated schema-invalid output (e.g. malformed JSON or schema violation)
        if self.corrupt_json_times > 0:
            self.corrupt_json_times -= 1
            raw_text = '{"malformed": "json", invalid_syntax'
            return LlmResponse(
                content=raw_text,
                parsed=None,
                usage=TokenUsage(input_tokens=150, output_tokens=20),
                latency_ms=self.simulated_latency_ms,
                finish_reason="stop",
            )

        content = json.dumps(self.default_payload)
        tokens_in = max(10, len(request.prompt) // 4)
        tokens_out = max(10, len(content) // 4)

        return LlmResponse(
            content=content,
            parsed=self.default_payload,
            usage=TokenUsage(
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                cached_input_tokens=0,
            ),
            latency_ms=self.simulated_latency_ms,
            finish_reason="stop",
        )

    def classify_error(self, exc: Exception) -> ProviderErrorKind:
        if isinstance(exc, ProviderCallError):
            return exc.kind
        return ProviderErrorKind.UNAVAILABLE
