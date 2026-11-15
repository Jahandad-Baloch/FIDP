# packages/contracts/src/fidp_contracts/llm.py
"""LLM-facing contracts, usage accounting, reasoning models, and OpenTelemetry attributes."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from .common import ApiError, Confidence, Contract, JsonPointer
from .doctypes.base import DocumentType
from .settings import LlmProvider

# OpenTelemetry Attribute Constants
TRACING_ATTR_DOCUMENT_ID = "fidp.document_id"
TRACING_ATTR_RUN_ID = "fidp.run_id"
TRACING_ATTR_NODE_ID = "fidp.node_id"
TRACING_ATTR_TRACE_ID = "fidp.trace_id"
TRACING_ATTR_REASONING = "fidp.llm.reasoning"
TRACING_ATTR_REASONING_TOKENS = "fidp.llm.reasoning_tokens"


class TokenUsage(Contract):
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0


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
    reasoning: str | None = None
    usage: TokenUsage = TokenUsage()
    cost_usd: float | None = None
    latency_ms: int = 0
    finish_reason: str | None = None


class LlmExtractionEnvelope[T: BaseModel](Contract):
    extraction: T
    evidence: dict[JsonPointer, list[str]] = {}
    self_confidence: dict[JsonPointer, Confidence] = {}


class LlmCallRecord(Contract):
    """Unit of cost, latency, error, and reasoning trace accounting."""

    call_id: str
    user_id: str | None = None
    document_id: str | None = None
    run_id: str | None = None
    node_id: str | None = None
    provider: LlmProvider
    model: str
    prompt_id: str | None = None
    reasoning: str | None = None
    usage: TokenUsage = TokenUsage()
    cost_usd: float | None = None
    latency_ms: int = 0
    status: Literal["success", "error"] = "success"
    error: ApiError | None = None
    trace_id: str | None = None
    span_id: str | None = None
    started_at: datetime


class PromptVersion(Contract):
    prompt_id: str
    document_type: DocumentType
    content_hash: str
    schema_version: str
    template: str = ""


class UsageRecord(Contract):
    day: date
    user_id: str
    provider: LlmProvider
    model: str
    calls: int = 0
    errors: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


class UsageSummary(Contract):
    from_day: date
    to_day: date
    total_calls: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    by_day_model: list[UsageRecord] = []
