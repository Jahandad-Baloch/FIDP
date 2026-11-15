# File: apps/api/src/fidp_api/providers/retry.py
"""Bounded self-correcting schema retry loop for LLM extractions."""

from __future__ import annotations

import json
from typing import Any

from fidp_contracts.doctypes import DocumentType
from fidp_contracts.doctypes.registry import EXTRACTION_MODELS
from fidp_contracts.errors import ProviderErrorKind
from fidp_contracts.llm import LlmRequest, LlmResponse, TokenUsage
from fidp_contracts.settings import LlmSelection
from pydantic import BaseModel, SecretStr, ValidationError

from .base import LlmProviderAdapter, ProviderCallError

MAX_REPAIR_ATTEMPTS = 2


def extract_with_schema_retry(
    adapter: LlmProviderAdapter,
    request: LlmRequest,
    selection: LlmSelection,
    doc_type: DocumentType,
    api_key: SecretStr | None = None,
    max_repairs: int = MAX_REPAIR_ATTEMPTS,
) -> tuple[BaseModel, LlmResponse, int]:
    """Executes the extraction and validates against the Pydantic schema.

    If schema validation fails, feeds the validation error back to the model
    up to `max_repairs` times before raising ProviderCallError.
    Handles sidecar evidence without extra_forbidden validation errors.
    """
    model_cls = EXTRACTION_MODELS[doc_type]
    json_schema = model_cls.model_json_schema()
    current_prompt = request.prompt
    total_usage = TokenUsage()
    total_latency_ms = 0
    repair_attempts = 0

    while True:
        req = LlmRequest(
            model=request.model,
            prompt=current_prompt,
            system_prompt=request.system_prompt,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            json_schema=json_schema,
        )

        resp = adapter.complete(req, selection, api_key)
        total_usage.input_tokens += resp.usage.input_tokens
        total_usage.output_tokens += resp.usage.output_tokens
        total_usage.cached_input_tokens += resp.usage.cached_input_tokens
        total_usage.reasoning_tokens += resp.usage.reasoning_tokens
        total_latency_ms += resp.latency_ms

        parsed_data = resp.parsed
        if parsed_data is None:
            try:
                parsed_data = json.loads(resp.content)
            except Exception as exc:
                if repair_attempts >= max_repairs:
                    raise ProviderCallError(
                        ProviderErrorKind.BAD_REQUEST,
                        f"Failed to generate valid JSON after {repair_attempts} repairs: {exc}",
                    ) from exc
                repair_attempts += 1
                current_prompt = (
                    f"{request.prompt}\n\n"
                    f"PREVIOUS ATTEMPT OUTPUT:\n{resp.content}\n\n"
                    f"ERROR:\nYour response was not valid JSON: {exc}. Please return only clean, valid JSON."
                )
                continue

        try:
            # P0-7 FIX: Handle both LlmExtractionEnvelope structure and flat sidecar evidence
            raw_evidence: dict[str, Any] = {}
            raw_confidence: dict[str, Any] = {}
            target_data: Any = parsed_data

            if isinstance(parsed_data, dict):
                # Check if model returned envelope structure: {"extraction": {...}, "evidence": {...}}
                if "extraction" in parsed_data and isinstance(parsed_data["extraction"], dict):
                    target_data = parsed_data["extraction"]
                    if isinstance(parsed_data.get("evidence"), dict):
                        raw_evidence = parsed_data["evidence"]
                    if isinstance(parsed_data.get("self_confidence"), dict):
                        raw_confidence = parsed_data["self_confidence"]
                else:
                    # Flat format: pop sidecars before model_cls validation to avoid extra_forbidden
                    target_data = dict(parsed_data)
                    if "evidence" in target_data:
                        raw_evidence = target_data.pop("evidence")
                    if "self_confidence" in target_data:
                        raw_confidence = target_data.pop("self_confidence")

            # Validate extraction against strict model contract
            validated = model_cls.model_validate(target_data)

            # Preserve parsed envelope on response object so nodes.py extracts evidence
            clean_evidence = raw_evidence if isinstance(raw_evidence, dict) else {}
            clean_confidence = raw_confidence if isinstance(raw_confidence, dict) else {}

            envelope_dict = {
                "extraction": validated.model_dump(mode="json"),
                "evidence": clean_evidence,
                "self_confidence": clean_confidence,
            }

            accumulated_response = LlmResponse(
                content=resp.content,
                parsed=envelope_dict,
                reasoning=resp.reasoning,
                usage=total_usage,
                latency_ms=total_latency_ms,
                finish_reason=resp.finish_reason,
            )
            return validated, accumulated_response, repair_attempts

        except ValidationError as exc:
            if repair_attempts >= max_repairs:
                raise ProviderCallError(
                    ProviderErrorKind.BAD_REQUEST,
                    f"Extraction schema validation failed after {repair_attempts} repairs: {exc}",
                ) from exc

            repair_attempts += 1
            error_details = json.dumps(exc.errors(include_url=False), indent=2)
            current_prompt = (
                f"{request.prompt}\n\n"
                f"PREVIOUS INVALID ATTEMPT:\n{json.dumps(parsed_data, indent=2)}\n\n"
                f"VALIDATION ERRORS:\n{error_details}\n\n"
                f"Please fix the schema errors above and return the complete corrected JSON."
            )
