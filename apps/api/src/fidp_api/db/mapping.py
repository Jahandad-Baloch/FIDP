# FILE: apps/api/src/fidp_api/db/mapping.py
"""Contract <-> row conversion. Nested contract models go into JSON/JSONB in JSON mode (Decimal -> str)."""

from typing import Any

from fidp_contracts.artifacts import Artifact
from fidp_contracts.audit import AuditEvent
from fidp_contracts.doctypes.export import ExportRecord, ExportRequest
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.documents import DocumentRecord
from fidp_contracts.evaluation import EvalRun
from fidp_contracts.llm import LlmCallRecord, TokenUsage
from fidp_contracts.pipeline.jobs import Job, JobPayload
from fidp_contracts.pipeline.runs import PipelineNodeState, PipelineRun
from fidp_contracts.results import Correction
from fidp_contracts.settings import UserProfile, UserSettings
from fidp_contracts.webhooks import WebhookDelivery, WebhookEndpoint
from pydantic import BaseModel, TypeAdapter

from .models import (
    ArtifactRow,
    AuditEventRow,
    CorrectionRow,
    DocumentRow,
    EvalRunRow,
    ExportRow,
    JobRow,
    LlmCallRow,
    ResultRow,
    RunNodeRow,
    RunRow,
    UserRow,
    UserSettingsRow,
    WebhookDeliveryRow,
    WebhookEndpointRow,
)

_PAYLOAD = TypeAdapter(JobPayload)
_RESULT = TypeAdapter(AnyResult)


def _j(m: Any) -> Any:
    """JSON-column form of an optional contract model."""
    return m.model_dump(mode="json") if isinstance(m, BaseModel) else m


def _kwargs(c: BaseModel, json_fields: set[str]) -> dict[str, Any]:
    """Column values for `c`: scalars as Python objects, nested contract fields as JSON."""
    out = c.model_dump(exclude=json_fields)
    out.update(c.model_dump(mode="json", include=json_fields))
    return out


def _from_row[M: BaseModel](model: type[M], row: Any) -> M:
    return model.model_validate(row, from_attributes=True)


# ---- documents ---
def document_to_row(rec: DocumentRecord) -> DocumentRow:
    d = rec.model_dump(exclude={"llm"})
    for k in ("detected_type", "review_summary", "error"):
        d[k] = _j(getattr(rec, k))
    d["status"], d["requested_type"] = rec.status.value, str(rec.requested_type)
    return DocumentRow(**d)


def document_from_row(row: DocumentRow) -> DocumentRecord:
    return DocumentRecord.model_validate(row, from_attributes=True)


# ---- results (+ corrections) ----
_RESULT_JSON = {
    "document_info",
    "extraction",
    "validation",
    "field_meta",
    "node_ids",
    "provenance",
    "approval",
}


def result_to_row(res: AnyResult) -> ResultRow:
    d = res.model_dump(exclude={"corrections"} | _RESULT_JSON)
    d.update(res.model_dump(mode="json", include=_RESULT_JSON))
    d["document_type"] = res.document_type.value
    return ResultRow(**d)


def corrections_to_rows(res: AnyResult) -> list[CorrectionRow]:
    return [
        CorrectionRow(
            document_id=res.document_id,
            result_id=res.result_id,
            **{**c.model_dump(exclude={"old", "new"}), "old": _jv(c.old), "new": _jv(c.new)},
        )
        for c in res.corrections
    ]


def _jv(v: Any) -> Any:
    return TypeAdapter(object).dump_python(v, mode="json")


def row_to_result(row: ResultRow, corrections: list[CorrectionRow] | None = None) -> AnyResult:
    cols = (
        "result_id",
        "document_id",
        "run_id",
        "version",
        "parent_version",
        "document_type",
        "schema_version",
        "created_at",
        "created_by",
    )
    data = {c: getattr(row, c) for c in cols} | {c: getattr(row, c) for c in _RESULT_JSON}
    data["corrections"] = [
        Correction.model_validate(c, from_attributes=True) for c in (corrections or [])
    ]
    return _RESULT.validate_python(data)


# ---- artifacts / jobs / llm calls
def artifact_to_row(a: Artifact) -> ArtifactRow:
    return ArtifactRow(**a.model_dump())


def artifact_from_row(row: ArtifactRow) -> Artifact:
    return Artifact.model_validate(row, from_attributes=True)


def job_to_row(j: Job[Any]) -> JobRow:
    d = j.model_dump(exclude={"payload", "last_error"})
    return JobRow(**d, payload=_j(j.payload), last_error=_j(j.last_error))


def job_from_row(row: JobRow) -> Job[JobPayload]:
    d = {
        c: getattr(row, c)
        for c in (
            "job_id",
            "kind",
            "status",
            "priority",
            "idempotency_key",
            "attempts",
            "max_attempts",
            "run_after",
            "locked_by",
            "locked_at",
            "fence_token",
            "last_error",
            "created_at",
            "updated_at",
        )
    }
    return Job(**d, payload=_PAYLOAD.validate_python(row.payload))


def llm_call_to_row(c: LlmCallRecord) -> LlmCallRow:
    d = c.model_dump(exclude={"usage", "error"})
    return LlmCallRow(
        **d,
        tokens_in=c.usage.input_tokens,
        tokens_out=c.usage.output_tokens,
        tokens_cached=c.usage.cached_input_tokens,
        tokens_reasoning=c.usage.reasoning_tokens,
        error=_j(c.error),
    )


def llm_call_from_row(r: LlmCallRow) -> LlmCallRecord:
    d = {
        c: getattr(r, c)
        for c in (
            "call_id",
            "user_id",
            "document_id",
            "run_id",
            "node_id",
            "provider",
            "model",
            "prompt_id",
            "reasoning",
            "cost_usd",
            "latency_ms",
            "status",
            "error",
            "trace_id",
            "span_id",
            "started_at",
        )
    }
    return LlmCallRecord(
        **d,
        usage=TokenUsage(
            input_tokens=r.tokens_in,
            output_tokens=r.tokens_out,
            cached_input_tokens=r.tokens_cached,
            reasoning_tokens=getattr(r, "tokens_reasoning", 0) or 0,
        ),
    )


# ---- users / settings ----
def user_to_row(profile: UserProfile, created_at: Any) -> UserRow:
    return UserRow(**profile.model_dump(), created_at=created_at)


def user_from_row(row: UserRow) -> UserProfile:
    return _from_row(UserProfile, row)


def settings_to_row(s: UserSettings) -> UserSettingsRow:
    return UserSettingsRow(**_kwargs(s, {"llm", "hitl", "privacy", "ui"}))


def settings_from_row(row: UserSettingsRow) -> UserSettings:
    return _from_row(UserSettings, row)


# ---- runs ----
def run_to_rows(run: PipelineRun) -> tuple[RunRow, list[RunNodeRow]]:
    head = run.model_dump(exclude={"config", "error", "nodes"})
    head.update(run.model_dump(mode="json", include={"config", "error"}))
    nodes = [RunNodeRow(run_id=run.run_id, **_kwargs(n, {"metrics", "error"})) for n in run.nodes]
    return RunRow(**head), nodes


def run_from_rows(row: RunRow, node_rows: list[RunNodeRow]) -> PipelineRun:
    nodes = [_from_row(PipelineNodeState, n) for n in node_rows]
    base = {c: getattr(row, c) for c in PipelineRun.model_fields if c != "nodes"}
    return PipelineRun(**base, nodes=nodes)


# ---- exports / webhooks / audit / eval ----
def export_to_row(rec: ExportRecord, request: ExportRequest | None = None) -> ExportRow:
    return ExportRow(**_kwargs(rec, {"error"}), request=_j(request))


def export_from_row(row: ExportRow) -> ExportRecord:
    return _from_row(ExportRecord, row)


def endpoint_to_row(ep: WebhookEndpoint, secret_encrypted: str) -> WebhookEndpointRow:
    return WebhookEndpointRow(**_kwargs(ep, {"events"}), secret_encrypted=secret_encrypted)


def endpoint_from_row(row: WebhookEndpointRow) -> WebhookEndpoint:
    return _from_row(WebhookEndpoint, row)


def delivery_to_row(d: WebhookDelivery) -> WebhookDeliveryRow:
    return WebhookDeliveryRow(**_kwargs(d, {"last_error"}))


def delivery_from_row(row: WebhookDeliveryRow) -> WebhookDelivery:
    return _from_row(WebhookDelivery, row)


def audit_to_row(e: AuditEvent) -> AuditEventRow:
    return AuditEventRow(**_kwargs(e, {"details"}))


def audit_from_row(row: AuditEventRow) -> AuditEvent:
    return _from_row(AuditEvent, row)


def eval_run_to_row(run: EvalRun) -> EvalRunRow:
    return EvalRunRow(**_kwargs(run, {"aligner", "llm", "aggregate", "cases"}))


def eval_run_from_row(row: EvalRunRow) -> EvalRun:
    return _from_row(EvalRun, row)
