# apps/api/src/fidp_api/pipeline/nodes.py
"""Pure node implementations for the LangGraph document processing pipeline."""

import re
import tempfile
import time
from pathlib import Path
from typing import Any

from fidp_api.db.mapping import (
    artifact_to_row,
    corrections_to_rows,
    result_to_row,
    row_to_result,
)
from fidp_api.db.models import ArtifactRow, DocumentRow, ResultRow
from fidp_api.db.usage import record_call
from fidp_api.pipeline.audit import audit_node
from fidp_api.pipeline.context import get_pipeline_context
from fidp_api.pipeline.notify import publish_event
from fidp_api.pipeline.prompts import build_evidence_text, build_extraction_prompt
from fidp_api.providers.retry import extract_with_schema_retry
from fidp_api.security import resolve_api_key
from fidp_contracts.artifacts import Artifact, ArtifactKind
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.bank_statement import BankStatementExtraction, BankStatementResult
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.doctypes.invoice import InvoiceExtraction, InvoiceResult
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.documents import DetectedType, DocumentStatus
from fidp_contracts.errors import ProviderErrorKind, error_from_exception
from fidp_contracts.layout import LayoutIndex
from fidp_contracts.llm import (
    TRACING_ATTR_DOCUMENT_ID,
    TRACING_ATTR_NODE_ID,
    TRACING_ATTR_REASONING_TOKENS,
    TRACING_ATTR_RUN_ID,
    LlmCallRecord,
    LlmRequest,
)
from fidp_contracts.pipeline.kinds import NodeKind, NodeStatus
from fidp_contracts.pipeline.runs import (
    ArtifactReadyEvent,
    DocumentStatusEvent,
    ResultUpdatedEvent,
    RunStatusEvent,
)
from fidp_contracts.pipeline.state import (
    AlignOutput,
    ClassifyOutput,
    ExtractOutput,
    GeometryOutput,
    HitlInterrupt,
    PipelineState,
    ValidateOutput,
)
from fidp_contracts.provenance import Link, LinkStatus
from fidp_contracts.settings import LlmProvider, PrivacyPolicy
from fidp_core.aligner import align_document, build_field_meta
from fidp_core.aligner.engine import AlignmentOutput
from fidp_core.doctypes import get_profile
from fidp_core.doctypes.bank_statement import build_document_info as build_statement_info
from fidp_core.doctypes.invoice import build_document_info as build_invoice_info
from fidp_core.geometry.geometry_index import GeometryIndex
from fidp_core.geometry.layout_adapter import layout_from_geometry_dict
from fidp_core.review import compute_review_items, summarize
from fidp_core.validation import validate_bank_statement, validate_invoice
from sqlalchemy import func, select

from ..db.models import CredentialRow
from ..providers.base import ProviderCallError
from ..security import CredentialVault
from ..tracing import get_current_span_id, get_current_trace_id, start_span


def _load_layout(ctx: Any, artifact_id: str) -> LayoutIndex:
    art = (
        ctx.session.execute(select(ArtifactRow).where(ArtifactRow.artifact_id == artifact_id))
        .scalars()
        .one()
    )
    return LayoutIndex.model_validate_json(ctx.storage.get(art.storage_uri))


def _mask_token(tok: str) -> str:
    return f"{tok[0]}***" if len(tok) > 1 else tok


def _apply_privacy_to_statement(
    stmt: BankStatementExtraction, privacy: PrivacyPolicy
) -> BankStatementExtraction:
    updates: dict[str, Any] = {}
    if privacy.mask_account_numbers and stmt.account_number_masked:
        compact = re.sub(r"\s+", "", stmt.account_number_masked)
        if len(compact) > 4 and not compact.startswith("*"):
            updates["account_number_masked"] = f"****{compact[-4:]}"

    if stmt.account_holder:
        tokens = stmt.account_holder.split()
        if privacy.mask_account_holder and tokens:
            updates["account_holder"] = " ".join(_mask_token(t) for t in tokens)
        elif privacy.mask_last_name and len(tokens) >= 2:
            updates["account_holder"] = " ".join([*tokens[:-1], _mask_token(tokens[-1])])

    return stmt.model_copy(update=updates) if updates else stmt


@audit_node(NodeKind.INGEST, "ingest")
def node_ingest(state: PipelineState) -> PipelineState:
    ctx = get_pipeline_context()
    art = (
        ctx.session.execute(
            select(ArtifactRow).where(ArtifactRow.artifact_id == state.source_artifact_id)
        )
        .scalars()
        .first()
    )
    if not art:
        raise ValueError(f"Source artifact {state.source_artifact_id} not found.")

    pdf_bytes = ctx.storage.get(art.storage_uri)
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header.")
    if len(pdf_bytes) < 64:
        raise ValueError("PDF file is truncated or empty.")

    doc_row = (
        ctx.session.execute(select(DocumentRow).where(DocumentRow.document_id == state.document_id))
        .scalars()
        .one()
    )

    # Abort if document was cancelled while waiting in queue
    if doc_row.status == DocumentStatus.CANCELLED.value:
        raise ValueError(f"Document {state.document_id} was cancelled before processing started.")

    doc_row.status = DocumentStatus.PROCESSING.value
    doc_row.updated_at = utcnow()
    ctx.session.flush()

    publish_event(
        ctx.session,
        DocumentStatusEvent(document_id=state.document_id, status=DocumentStatus.PROCESSING),
        state.run_id,
    )
    publish_event(
        ctx.session,
        RunStatusEvent(
            run_id=state.run_id, document_id=state.document_id, status=NodeStatus.RUNNING
        ),
        state.run_id,
    )

    return state


@audit_node(NodeKind.GEOMETRY, "geometry")
def node_geometry(state: PipelineState) -> PipelineState:
    ctx = get_pipeline_context()
    art = (
        ctx.session.execute(
            select(ArtifactRow).where(ArtifactRow.artifact_id == state.source_artifact_id)
        )
        .scalars()
        .one()
    )
    pdf_bytes = ctx.storage.get(art.storage_uri)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(pdf_bytes)
        tmp.close()
        index = GeometryIndex.build(tmp.name)
    Path(tmp.name).unlink(missing_ok=True)

    layout_index = layout_from_geometry_dict(index.to_dict())
    layout_json = layout_index.model_dump_json(by_alias=True).encode("utf-8")

    storage_uri = ctx.storage.put(state.user_id, layout_json, "json")
    artifact_id = new_id("art")
    artifact = Artifact(
        artifact_id=artifact_id,
        document_id=state.document_id,
        run_id=state.run_id,
        kind=ArtifactKind.LAYOUT_INDEX,
        storage_uri=storage_uri,
        sha256=art.sha256,
        size_bytes=len(layout_json),
        content_type="application/json",
        created_at=utcnow(),
    )
    ctx.session.add(artifact_to_row(artifact))
    ctx.session.flush()

    publish_event(
        ctx.session,
        ArtifactReadyEvent(
            document_id=state.document_id,
            artifact_id=artifact_id,
            kind=ArtifactKind.LAYOUT_INDEX.value,
        ),
        state.run_id,
    )

    # Determine real document pages with meaningful text
    # ignore trailing blank/furniture-only pages
    real_pages = set()
    for ln in layout_index.lines:
        clean = ln.text.strip().strip("-|—_")
        if clean and ln.region != "furniture":
            real_pages.add(ln.page)
    effective_page_count = max(len(real_pages), 1)

    state.geometry = GeometryOutput(
        layout_artifact_id=artifact_id,
        page_count=effective_page_count,
        word_count=len(layout_index.words),
        table_rows=sum(len(t.rows) for t in layout_index.tables),
        checks=layout_index.checks,
    )

    # Persist page_count on DocumentRow so the UI and viewer receive the true total page count
    doc_row = (
        ctx.session.execute(select(DocumentRow).where(DocumentRow.document_id == state.document_id))
        .scalars()
        .one()
    )
    doc_row.page_count = effective_page_count
    ctx.session.flush()

    return state


@audit_node(NodeKind.CLASSIFY, "classify")
def node_classify(state: PipelineState) -> PipelineState:
    ctx = get_pipeline_context()
    assert state.geometry is not None, "Geometry output required before classification"

    layout = _load_layout(ctx, state.geometry.layout_artifact_id)
    # Stratified sample: first 150 words and last 100 words
    sample_words = layout.words[:150] + (layout.words[-100:] if len(layout.words) > 150 else [])
    text_corpus = " ".join(w.text.lower() for w in sample_words)

    is_statement = any(
        kw in text_corpus
        for kw in [
            "opening balance",
            "closing balance",
            "withdrawn",
            "deposited",
            "statement period",
            "account summary",
        ]
    )
    is_invoice = any(
        kw in text_corpus
        for kw in ["invoice", "tax invoice", "bill to", "subtotal", "due date", "unit price"]
    )

    if str(state.config.document_type) != "auto":
        detected = DocumentType(state.config.document_type)
        confidence = 1.0
    else:
        if is_statement and not is_invoice:
            detected = DocumentType.BANK_STATEMENT
            confidence = 0.95
        elif is_invoice and not is_statement:
            detected = DocumentType.INVOICE
            confidence = 0.95
        else:
            detected = DocumentType.INVOICE if is_invoice else DocumentType.BANK_STATEMENT
            confidence = 0.75

    state.classify = ClassifyOutput(
        detected=DetectedType(type=detected, confidence=confidence, method="heuristic"),
        signals={"is_statement": float(is_statement), "is_invoice": float(is_invoice)},
    )

    # Transition pipeline config to the detected concrete type
    state.config.document_type = detected
    state.config.pipeline_id = f"{detected.value}.default"

    doc_row = (
        ctx.session.execute(select(DocumentRow).where(DocumentRow.document_id == state.document_id))
        .scalars()
        .one()
    )
    doc_row.detected_type = state.classify.detected.model_dump(mode="json")
    ctx.session.flush()
    return state


@audit_node(NodeKind.EXTRACT, "extract")
def node_extract(state: PipelineState) -> PipelineState:
    ctx = get_pipeline_context()
    assert state.geometry is not None, "Geometry output required before extraction"

    adapter = ctx.providers.get(state.config.llm.provider)
    api_key = resolve_api_key(
        ctx.session,
        state.config.llm.credential_id,
        state.user_id,
        expected_provider=state.config.llm.provider,
        org_id=state.org_id,
    )

    # Include LlmProvider.OPENAI_COMPATIBLE in auto-fallback credential resolution
    if not api_key and state.config.llm.provider in (
        LlmProvider.OPENROUTER,
        LlmProvider.OPENAI,
        LlmProvider.ANTHROPIC,
        LlmProvider.GOOGLE,
        LlmProvider.COHERE,
        LlmProvider.OPENAI_COMPATIBLE,
    ):
        cred_row = (
            ctx.session.execute(
                select(CredentialRow)
                .where(
                    CredentialRow.user_id == state.user_id,
                    CredentialRow.provider == state.config.llm.provider.value,
                    CredentialRow.status == "active",
                )
                .order_by(CredentialRow.created_at.desc())
            )
            .scalars()
            .first()
        )
        if cred_row:
            vault = CredentialVault()
            api_key = vault.decrypt_key(cred_row.encrypted_key)

    # Fail fast before firing network requests without an Authorization header
    if not api_key and state.config.llm.provider == LlmProvider.OPENROUTER:
        raise ProviderCallError(
            ProviderErrorKind.AUTH,
            "No active API key found for OpenRouter. Please select or add an API key in Settings > Vault Credentials.",
        )

    layout = _load_layout(ctx, state.geometry.layout_artifact_id)
    evidence_text = build_evidence_text(layout)
    sys_prompt, user_prompt = build_extraction_prompt(
        state.config.document_type,
        evidence_text,
        privacy=state.config.privacy,
    )

    request = LlmRequest(
        model=state.config.llm.model,
        prompt=user_prompt,
        system_prompt=sys_prompt,
        temperature=state.config.llm.temperature,
    )

    started_at = utcnow()
    t0 = time.perf_counter()
    trace_id = get_current_trace_id()
    span_id = get_current_span_id()

    with start_span(
        "pipeline.node.extract",
        {
            TRACING_ATTR_DOCUMENT_ID: state.document_id,
            TRACING_ATTR_RUN_ID: state.run_id,
            TRACING_ATTR_NODE_ID: "extract",
            "gen_ai.system": state.config.llm.provider.value,
            "gen_ai.request.model": state.config.llm.model,
        },
    ) as span:
        try:
            validated_payload, resp, repairs = extract_with_schema_retry(
                adapter=adapter,
                request=request,
                selection=state.config.llm,
                doc_type=state.config.document_type,
                api_key=api_key,
            )
        except Exception as exc:
            err_latency_ms = int((time.perf_counter() - t0) * 1000)
            err_rec = LlmCallRecord(
                call_id=new_id("call"),
                user_id=state.user_id,
                document_id=state.document_id,
                run_id=state.run_id,
                node_id="extract",
                provider=state.config.llm.provider,
                model=state.config.llm.model,
                latency_ms=err_latency_ms,
                status="error",
                error=error_from_exception(exc, trace_id=trace_id),
                trace_id=trace_id,
                span_id=span_id,
                started_at=started_at,
            )
            record_call(ctx.session, err_rec)
            # Commit immediately so @audit_node's rollback on re-raise does not discard the error ledger row
            ctx.session.commit()
            if span is not None:
                span.record_exception(exc)
            raise

        if span is not None:
            span.set_attribute("gen_ai.usage.input_tokens", resp.usage.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", resp.usage.output_tokens)
            span.set_attribute(TRACING_ATTR_REASONING_TOKENS, resp.usage.reasoning_tokens)

    # Extract sidecar evidence if provided
    evidence: dict[str, list[str]] = {}
    if resp.parsed and isinstance(resp.parsed, dict) and "evidence" in resp.parsed:
        raw_evidence = resp.parsed["evidence"]
        if isinstance(raw_evidence, dict):
            for ptr, lines in raw_evidence.items():
                if isinstance(lines, list):
                    evidence[str(ptr)] = [str(line) for line in lines]
                elif isinstance(lines, str):
                    evidence[str(ptr)] = [lines]

    # Persist actual provider cost if reported on response
    call_rec = LlmCallRecord(
        call_id=new_id("call"),
        user_id=state.user_id,
        document_id=state.document_id,
        run_id=state.run_id,
        node_id="extract",
        provider=state.config.llm.provider,
        model=state.config.llm.model,
        reasoning=resp.reasoning,
        usage=resp.usage,
        cost_usd=getattr(resp, "cost_usd", None),
        latency_ms=resp.latency_ms,
        status="success",
        trace_id=get_current_trace_id(),
        span_id=get_current_span_id(),
        started_at=utcnow(),
    )
    record_call(ctx.session, call_rec)
    ctx.session.flush()

    state.extract = ExtractOutput(
        llm_call=call_rec,
        extraction=validated_payload.model_dump(mode="json"),
        evidence=evidence,
        schema_valid=True,
        repair_attempts=repairs,
    )
    return state


@audit_node(NodeKind.ALIGN, "align")
def node_align(state: PipelineState) -> PipelineState:
    ctx = get_pipeline_context()
    assert state.geometry is not None, "Geometry output required before alignment"
    assert state.extract is not None, "Extraction output required before alignment"

    layout_index = _load_layout(ctx, state.geometry.layout_artifact_id)
    profile = get_profile(state.config.document_type)

    alignment_output = align_document(
        layout=layout_index,
        extraction=state.extract.extraction,
        profile=profile,
        evidence=state.extract.evidence,
    )

    state.align = AlignOutput(
        provenance=alignment_output.provenance,
        node_ids=alignment_output.node_ids,
        report=alignment_output.report,
    )
    return state


@audit_node(NodeKind.VALIDATE, "validate")
def node_validate(state: PipelineState) -> PipelineState:
    if state.error is not None:
        return state

    ctx = get_pipeline_context()
    assert state.geometry is not None, "Geometry output required before validation"
    assert state.extract is not None, "Extraction output required before validation"
    assert state.align is not None, "Alignment output required before validation"

    doc_type = state.config.document_type
    res_id = new_id("res")
    state.result_id = res_id

    # 1. Lock the parent DocumentRow (valid for FOR UPDATE) to serialize increments
    doc_row = (
        ctx.session.execute(
            select(DocumentRow)
            .where(DocumentRow.document_id == state.document_id)
            .with_for_update()
        )
        .scalars()
        .one()
    )

    # 2. Compute next version WITHOUT FOR UPDATE on the aggregate
    max_ver = ctx.session.execute(
        select(func.coalesce(func.max(ResultRow.version), 0)).where(
            ResultRow.document_id == state.document_id
        )
    ).scalar_one()
    next_version = max_ver + 1

    result_envelope: AnyResult
    if doc_type == DocumentType.BANK_STATEMENT:
        parsed_statement = BankStatementExtraction.model_validate(state.extract.extraction)
        parsed_statement = _apply_privacy_to_statement(parsed_statement, state.config.privacy)
        # If an intentionally masked account_holder could not be aligned literally,
        # mark as DERIVED
        if (
            (state.config.privacy.mask_account_holder or state.config.privacy.mask_last_name)
            and "/account_holder" in state.align.provenance.links
            and state.align.provenance.links["/account_holder"].status == LinkStatus.UNLINKED
        ):
            old_link = state.align.provenance.links["/account_holder"]
            state.align.provenance.links["/account_holder"] = Link(
                node_id=old_link.node_id,
                status=LinkStatus.DERIVED,
                method="derived",
                note="redacted per privacy policy",
            )
            state.align.provenance.recompute_stats()

        val_report = validate_bank_statement(parsed_statement)
        doc_info = build_statement_info(parsed_statement, state.geometry.page_count)
        result_envelope = BankStatementResult(
            result_id=res_id,
            document_id=state.document_id,
            run_id=state.run_id,
            version=next_version,
            parent_version=max_ver if max_ver > 0 else None,
            schema_version=state.config.schema_version,
            created_at=utcnow(),
            created_by="system",
            document_info=doc_info,
            extraction=parsed_statement,
            validation=val_report,
            node_ids=state.align.node_ids,
            provenance=state.align.provenance,
        )
    else:
        parsed_invoice = InvoiceExtraction.model_validate(state.extract.extraction)
        val_report = validate_invoice(parsed_invoice)
        doc_info = build_invoice_info(parsed_invoice, state.geometry.page_count)
        result_envelope = InvoiceResult(
            result_id=res_id,
            document_id=state.document_id,
            run_id=state.run_id,
            version=next_version,
            parent_version=max_ver if max_ver > 0 else None,
            schema_version=state.config.schema_version,
            created_at=utcnow(),
            created_by="system",
            document_info=doc_info,
            extraction=parsed_invoice,
            validation=val_report,
            node_ids=state.align.node_ids,
            provenance=state.align.provenance,
        )

    align_out = AlignmentOutput(
        provenance=state.align.provenance,
        node_ids=state.align.node_ids,
        report=state.align.report,
    )
    result_envelope.field_meta = build_field_meta(align_out)
    review_items = compute_review_items(result_envelope, state.config.hitl)
    review_summary = summarize(review_items)

    val_output = ValidateOutput(
        report=val_report,
        review_summary=review_summary,
    )
    state.validate_ = val_output

    row = result_to_row(result_envelope)
    ctx.session.add(row)
    ctx.session.flush()
    c_rows = corrections_to_rows(result_envelope)
    if c_rows:
        ctx.session.add_all(c_rows)
        ctx.session.flush()

    # 3. Update document pointers using the already-locked doc_row
    doc_row.current_result_id = res_id
    doc_row.current_result_version = next_version
    doc_row.review_summary = review_summary.model_dump(mode="json")
    ctx.session.flush()

    publish_event(
        ctx.session,
        ResultUpdatedEvent(document_id=state.document_id, result_id=res_id, version=next_version),
        state.run_id,
    )

    return state


@audit_node(NodeKind.HITL_GATE, "hitl_gate")
def node_hitl_gate(state: PipelineState) -> PipelineState:
    if state.error is not None:
        return state

    ctx = get_pipeline_context()
    doc_row = (
        ctx.session.execute(select(DocumentRow).where(DocumentRow.document_id == state.document_id))
        .scalars()
        .one()
    )

    res_id = state.result_id or doc_row.current_result_id
    if not res_id:
        raise ValueError("Result ID must be generated before HITL gate")
    state.result_id = res_id

    val_out = state.validate_ or getattr(state, "validate", None)
    if val_out is None:
        res_row = (
            ctx.session.execute(select(ResultRow).where(ResultRow.result_id == res_id))
            .scalars()
            .one()
        )
        res = row_to_result(res_row)
        items = compute_review_items(res, state.config.hitl)
        val_out = ValidateOutput(
            report=res.validation,
            review_summary=summarize(items),
        )
        state.validate_ = val_out

    policy = state.config.hitl
    summary = val_out.review_summary
    checks_passed = val_out.report.passed

    needs_review = (
        summary.pending > 0 or not checks_passed or (policy.auto_approve_when_clean is False)
    )

    if needs_review:
        reasons: list[str] = []
        if not checks_passed:
            reasons.append("arithmetic_checks_failed")
        if summary.pending > 0:
            reasons.append(f"{summary.pending}_fields_need_review")
        if not policy.auto_approve_when_clean:
            reasons.append("auto_approve_disabled")

        current_ver = doc_row.current_result_version or 1
        state.hitl = HitlInterrupt(
            run_id=state.run_id,
            document_id=state.document_id,
            result_id=res_id,
            version=current_ver,
            review_summary=summary,
            reasons=reasons,
            created_at=utcnow(),
        )
        doc_row.status = DocumentStatus.NEEDS_REVIEW.value
    else:
        doc_row.status = DocumentStatus.APPROVED.value

    doc_row.updated_at = utcnow()

    next_doc_status = DocumentStatus.NEEDS_REVIEW if needs_review else DocumentStatus.APPROVED
    next_run_status = NodeStatus.WAITING_HUMAN if needs_review else NodeStatus.SUCCEEDED

    publish_event(
        ctx.session,
        DocumentStatusEvent(document_id=state.document_id, status=next_doc_status),
        state.run_id,
    )
    publish_event(
        ctx.session,
        RunStatusEvent(run_id=state.run_id, document_id=state.document_id, status=next_run_status),
        state.run_id,
    )

    ctx.session.flush()
    return state
