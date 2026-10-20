"""LLM-facing contracts and OpenTelemetry constants."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from .common import Confidence, Contract, JsonPointer
from .doctypes.base import DocumentType

T = TypeVar("T", bound=BaseModel)


# ---- OpenTelemetry attribute constants ----
TRACING_ATTR_DOCUMENT_ID = "fidp.document_id"
TRACING_ATTR_RUN_ID = "fidp.run_id"
TRACING_ATTR_NODE_ID = "fidp.node_id"
TRACING_ATTR_TRACE_ID = "fidp.trace_id"


class ProviderError(StrEnum):
    RATE_LIMIT = "rate_limit"
    AUTH_FAILURE = "auth_failure"
    CONTEXT_LENGTH = "context_length"
    REFUSAL = "refusal"
    PROVIDER_UNAVAILABLE = "provider_unavailable"


class TokenUsage(Contract):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float | None = None


class LlmRequest(Contract):
    model: str
    prompt: str
    system_prompt: str | None = None
    temperature: float = 0.0
    max_tokens: int | None = None
    json_schema: dict[str, Any] | None = None


class LlmResponse(Contract):
    content: str
    parsed: dict[str, Any] | None = None
    usage: TokenUsage = TokenUsage()
    latency_ms: int = 0
    finish_reason: str | None = None


class LlmExtractionEnvelope(Contract, Generic[T]):
    """What the model returns: schema-valid payload plus a *sidecar* of hints.
    Evidence line ids are priors for the aligner, never ground truth."""

    extraction: T
    evidence: dict[JsonPointer, list[str]] = {}  # pointer -> layout line ids, e.g. "p2L14"
    self_confidence: dict[JsonPointer, Confidence] = {}  # optional model self-rating


class LlmCallRecord(Contract):
    call_id: str
    run_id: str | None = None
    document_id: str | None = None
    node_id: str | None = None
    model: str
    prompt_version: str | None = None
    usage: TokenUsage = TokenUsage()
    latency_ms: int = 0
    trace_id: str | None = None
    created_at: datetime


class PromptVersion(Contract):
    prompt_id: str
    document_type: DocumentType
    content_hash: str
    schema_version: str
    template: str = ""


class UsageRecord(Contract):
    date: str  # YYYY-MM-DD
    user_id: str
    model: str
    calls_count: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


class UsageSummary(Contract):
    total_cost_usd: float = 0.0
    total_calls: int = 0
    total_tokens: int = 0
    by_model: dict[str, float] = {}
    by_day: list[UsageRecord] = []
