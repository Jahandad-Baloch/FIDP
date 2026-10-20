# FILE: packages/contracts/src/fidp_contracts/errors.py
"""Error codes, provider error taxonomy, and error factory."""

from enum import StrEnum
from typing import Any

from .common import ApiError, Contract


class ErrorCode(StrEnum):
    # provider
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RATE_LIMIT = "provider_rate_limit"
    PROVIDER_AUTH = "provider_auth"
    PROVIDER_CONTEXT_LENGTH = "provider_context_length"
    PROVIDER_REFUSAL = "provider_refusal"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CREDENTIAL_MISSING = "credential_missing"
    # document / pipeline
    PDF_UNREADABLE = "pdf_unreadable"
    PDF_ENCRYPTED = "pdf_encrypted"
    PDF_TOO_LARGE = "pdf_too_large"
    UNSUPPORTED_TYPE = "unsupported_type"
    CLASSIFY_LOW_CONFIDENCE = "classify_low_confidence"
    LAYOUT_NOT_FOUND = "layout_not_found"
    SCHEMA_INVALID = "schema_invalid"
    EXTRACTION_EMPTY = "extraction_empty"
    ALIGNMENT_FAILED = "alignment_failed"
    # api
    VERSION_CONFLICT = "version_conflict"
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    UNAUTHENTICATED = "unauthenticated"
    VALIDATION_ERROR = "validation_error"
    CANCELLED = "cancelled"
    WEBHOOK_FAILED = "webhook_failed"
    INTERNAL = "internal"


class ErrorSpec(Contract):
    http_status: int
    retryable: bool
    user_message: str


def _s(status: int, retry: bool, msg: str) -> ErrorSpec:
    return ErrorSpec(http_status=status, retryable=retry, user_message=msg)


E = ErrorCode
ERROR_SPECS: dict[ErrorCode, ErrorSpec] = {
    E.PROVIDER_TIMEOUT: _s(504, True, "The AI provider took too long to respond."),
    E.PROVIDER_RATE_LIMIT: _s(
        429, True, "The AI provider is rate-limiting requests. Retrying shortly."
    ),
    E.PROVIDER_AUTH: _s(401, False, "The API key was rejected. Check your key in Settings."),
    E.PROVIDER_CONTEXT_LENGTH: _s(422, False, "The document is too long for the selected model."),
    E.PROVIDER_REFUSAL: _s(422, False, "The model declined to process this document."),
    E.PROVIDER_UNAVAILABLE: _s(503, True, "The AI provider is temporarily unavailable."),
    E.CREDENTIAL_MISSING: _s(400, False, "No API key is configured for the selected provider."),
    E.PDF_UNREADABLE: _s(422, False, "The PDF could not be read."),
    E.PDF_ENCRYPTED: _s(422, False, "The PDF is password-protected."),
    E.PDF_TOO_LARGE: _s(413, False, "The PDF exceeds the size limit."),
    E.UNSUPPORTED_TYPE: _s(415, False, "This document type is not supported."),
    E.CLASSIFY_LOW_CONFIDENCE: _s(
        422, False, "The document type could not be determined confidently."
    ),
    E.LAYOUT_NOT_FOUND: _s(422, False, "The expected table or layout was not found in the PDF."),
    E.SCHEMA_INVALID: _s(502, True, "The model returned data that did not match the schema."),
    E.EXTRACTION_EMPTY: _s(422, False, "Nothing could be extracted from the document."),
    E.ALIGNMENT_FAILED: _s(500, False, "Linking values to the PDF failed."),
    E.VERSION_CONFLICT: _s(409, False, "This result was changed elsewhere. Reload and retry."),
    E.NOT_FOUND: _s(404, False, "Not found."),
    E.FORBIDDEN: _s(403, False, "You do not have access to this resource."),
    E.UNAUTHENTICATED: _s(401, False, "Please sign in."),
    E.VALIDATION_ERROR: _s(422, False, "The request was invalid."),
    E.CANCELLED: _s(409, False, "The operation was cancelled."),
    E.WEBHOOK_FAILED: _s(502, True, "Webhook delivery failed."),
    E.INTERNAL: _s(500, False, "Something went wrong on our side."),
}


def make_error(
    code: ErrorCode,
    message: str | None = None,
    *,
    details: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> ApiError:
    spec = ERROR_SPECS[code]
    return ApiError(
        code=code.value,
        message=message or spec.user_message,
        details=details,
        retryable=spec.retryable,
        trace_id=trace_id,
    )


class ProviderErrorKind(StrEnum):
    """What provider adapters normalize SDK exceptions into."""

    RATE_LIMIT = "rate_limit"
    AUTH = "auth"
    CONTEXT_LENGTH = "context_length"
    REFUSAL = "refusal"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    BAD_REQUEST = "bad_request"


PROVIDER_ERROR_CODE: dict[ProviderErrorKind, ErrorCode] = {
    ProviderErrorKind.RATE_LIMIT: E.PROVIDER_RATE_LIMIT,
    ProviderErrorKind.AUTH: E.PROVIDER_AUTH,
    ProviderErrorKind.CONTEXT_LENGTH: E.PROVIDER_CONTEXT_LENGTH,
    ProviderErrorKind.REFUSAL: E.PROVIDER_REFUSAL,
    ProviderErrorKind.TIMEOUT: E.PROVIDER_TIMEOUT,
    ProviderErrorKind.UNAVAILABLE: E.PROVIDER_UNAVAILABLE,
    ProviderErrorKind.BAD_REQUEST: E.SCHEMA_INVALID,
}
