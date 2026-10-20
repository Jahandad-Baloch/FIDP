"""Contract <-> row conversion. Nested contract models go into JSON/JSONB in JSON mode (Decimal -> str)."""

from fidp_contracts.artifacts import Artifact
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.documents import DocumentRecord
from fidp_contracts.llm import LlmCallRecord, TokenUsage
from fidp_contracts.pipeline.jobs import Job, JobPayload
from fidp_contracts.results import Correction, ExtractionResult
from pydantic import BaseModel, TypeAdapter

from .models import ArtifactRow, CorrectionRow, DocumentRow, JobRow, LlmCallRow, ResultRow

_PAYLOAD = TypeAdapter(JobPayload)
_RESULT = TypeAdapter(AnyResult)
_j = lambda m: m.model_dump(mode="json") if isinstance(m, BaseModel) else m


# ---- documents ------------------------------------------------------------------------------
def document_to_row(rec: DocumentRecord) -> DocumentRow:
    d = rec.model_dump()
    for k in ("detected_type", "review_summary", "error"):
        d[k] = _j(getattr(rec, k))
    d["status"], d["requested_type"] = rec.status.value, str(rec.requested_type)
    return DocumentRow(**d)


def document_from_row(row: DocumentRow) -> DocumentRecord:
    return DocumentRecord.model_validate(row, from_attributes=True)


# ---- results (+ corrections) ----------------------------------------------------------------
_RESULT_JSON = {
    "document_info",
    "extraction",
    "validation",
    "field_meta",
    "node_ids",
    "provenance",
    "approval",
}


def result_to_row(res: ExtractionResult) -> ResultRow:
    d = res.model_dump(exclude={"corrections"} | _RESULT_JSON)
    d.update(res.model_dump(mode="json", include=_RESULT_JSON))
    d["document_type"] = res.document_type.value
    return ResultRow(**d)


def corrections_to_rows(res: ExtractionResult) -> list[CorrectionRow]:
    return [
        CorrectionRow(
            document_id=res.document_id,
            result_id=res.result_id,
            **{**c.model_dump(exclude={"old", "new"}), "old": _jv(c.old), "new": _jv(c.new)},
        )
        for c in res.corrections
    ]


def _jv(v):
    return TypeAdapter(object).dump_python(v, mode="json")


def row_to_result(
    row: ResultRow, corrections: list[CorrectionRow] | None = None
) -> ExtractionResult:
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


# ---- artifacts / jobs / llm calls ------------------------------------------------------------
def artifact_to_row(a: Artifact) -> ArtifactRow:
    return ArtifactRow(**a.model_dump())


def artifact_from_row(row: ArtifactRow) -> Artifact:
    return Artifact.model_validate(row, from_attributes=True)


def job_to_row(j: Job) -> JobRow:
    d = j.model_dump(exclude={"payload", "last_error"})
    return JobRow(**d, payload=_j(j.payload), last_error=_j(j.last_error))


def job_from_row(row: JobRow) -> Job:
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
        ),
    )
