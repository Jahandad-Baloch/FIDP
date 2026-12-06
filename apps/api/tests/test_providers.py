# FILE: apps/api/tests/test_providers.py
from decimal import Decimal

import pytest
from fidp_api.providers.base import ProviderCallError
from fidp_api.providers.fake import FakeProvider
from fidp_api.providers.retry import extract_with_schema_retry
from fidp_api.security import CredentialVault
from fidp_contracts.doctypes import DocumentType
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import LlmRequest
from fidp_contracts.settings import LlmProvider, LlmSelection


def test_fake_provider_deterministic_completion() -> None:
    payload = {
        "institution": "Royal Bank",
        "opening_balance": "500.00",
        "closing_balance": "750.00",
        "transactions": [
            {
                "date": "2023-01-10",
                "description": "Coffee Shop",
                "withdrawal": "5.00",
                "deposit": None,
                "balance": "495.00",
            }
        ],
    }
    provider = FakeProvider(default_payload=payload)
    selection = LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna")
    req = LlmRequest(model="gpt-6-luna", prompt="Extract bank statement")

    resp = provider.complete(req, selection, api_key=None)
    assert resp.parsed == payload
    assert resp.usage.input_tokens > 0
    assert resp.usage.output_tokens > 0
    assert resp.latency_ms == 15


def test_credential_vault_roundtrip() -> None:
    vault = CredentialVault(master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    raw_key = "sk-live-secret-key-12345678"

    encrypted, last4 = vault.encrypt_key(raw_key)
    assert last4 == "5678"
    assert encrypted != raw_key

    decrypted = vault.decrypt_key(encrypted)
    assert decrypted.get_secret_value() == raw_key


def test_schema_retry_loop_success_after_repair() -> None:
    """Verify that corrupt JSON is fed back to the model and repaired within max_repairs."""
    provider = FakeProvider(corrupt_json_times=1)
    selection = LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna")
    req = LlmRequest(model="gpt-6-luna", prompt="Extract statement")

    extraction, resp, repairs = extract_with_schema_retry(
        adapter=provider,
        request=req,
        selection=selection,
        doc_type=DocumentType.BANK_STATEMENT,
        max_repairs=2,
    )

    assert repairs == 1
    assert isinstance(extraction, BankStatementExtraction)
    assert extraction.opening_balance == Decimal("1000.00")
    assert resp.usage.input_tokens > 0


def test_schema_retry_loop_exceeds_max_repairs() -> None:
    """Verify that failing to validate after max_repairs raises ProviderCallError."""
    provider = FakeProvider(corrupt_json_times=3)
    selection = LlmSelection(provider=LlmProvider.OPENAI, model="gpt-6-luna")
    req = LlmRequest(model="gpt-6-luna", prompt="Extract statement")

    with pytest.raises(ProviderCallError) as exc_info:
        extract_with_schema_retry(
            adapter=provider,
            request=req,
            selection=selection,
            doc_type=DocumentType.BANK_STATEMENT,
            max_repairs=2,
        )

    assert exc_info.value.kind == ProviderErrorKind.BAD_REQUEST
