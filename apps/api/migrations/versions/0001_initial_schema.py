"""0001_initial_schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-10-24 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    # 1. users
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True, unique=True),
        sa.Column("org_id", sa.String(length=64), nullable=True),
        sa.Column("role", sa.String(length=16), server_default="admin", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 2. user_settings
    op.create_table(
        "user_settings",
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "default_document_type", sa.String(length=32), server_default="auto", nullable=False
        ),
        sa.Column("llm", json_type, nullable=False),
        sa.Column("hitl", json_type, nullable=False),
        sa.Column("ui", json_type, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 3. provider_credentials
    op.create_table(
        "provider_credentials",
        sa.Column("credential_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("encrypted_key", sa.Text(), nullable=False),
        sa.Column("last4", sa.String(length=4), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_provider_credentials_user_id", "provider_credentials", ["user_id"], unique=False
    )

    # 4. documents
    op.create_table(
        "documents",
        sa.Column("document_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "mime_type", sa.String(length=100), server_default="application/pdf", nullable=False
        ),
        sa.Column("source_artifact_id", sa.String(length=64), nullable=True),
        sa.Column("batch_id", sa.String(length=64), nullable=True),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("requested_type", sa.String(length=32), server_default="auto", nullable=False),
        sa.Column("detected_type", json_type, nullable=True),
        sa.Column("status", sa.String(length=24), server_default="uploaded", nullable=False),
        sa.Column("current_run_id", sa.String(length=64), nullable=True),
        sa.Column("current_result_id", sa.String(length=64), nullable=True),
        sa.Column("current_result_version", sa.Integer(), nullable=True),
        sa.Column("review_summary", json_type, nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", json_type, nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_user_status", "documents", ["user_id", "status"], unique=False)
    op.create_index("ix_documents_user_sha", "documents", ["user_id", "sha256"], unique=False)

    # 5. runs
    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=64),
            sa.ForeignKey("documents.document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("config", json_type, nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("parent_run_id", sa.String(length=64), nullable=True),
        sa.Column("triggered_by", sa.String(length=64), server_default="system", nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("error", json_type, nullable=True),
    )
    op.create_index("ix_runs_document_id", "runs", ["document_id"], unique=False)

    # 6. run_nodes
    op.create_table(
        "run_nodes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column(
            "run_id",
            sa.String(length=64),
            sa.ForeignKey("runs.run_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("node_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("attempt", sa.Integer(), server_default="1", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics", json_type, nullable=True),
        sa.Column("error", json_type, nullable=True),
        sa.Column("artifact_refs", json_type, nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.UniqueConstraint("run_id", "node_id", "attempt", name="uq_run_node_attempt"),
    )
    op.create_index("ix_run_nodes_run_id", "run_nodes", ["run_id"], unique=False)

    # 7. artifacts
    op.create_table(
        "artifacts",
        sa.Column("artifact_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=64),
            sa.ForeignKey("documents.document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("storage_uri", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("meta", json_type, nullable=False),
    )
    op.create_index("ix_artifacts_document_id", "artifacts", ["document_id"], unique=False)

    # 8. results
    op.create_table(
        "results",
        sa.Column("result_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=64),
            sa.ForeignKey("documents.document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("parent_version", sa.Integer(), nullable=True),
        sa.Column("document_type", sa.String(length=32), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("document_info", json_type, nullable=False),
        sa.Column("extraction", json_type, nullable=False),
        sa.Column("validation", json_type, nullable=False),
        sa.Column("field_meta", json_type, nullable=False),
        sa.Column("node_ids", json_type, nullable=False),
        sa.Column("provenance", json_type, nullable=False),
        sa.Column("approval", json_type, nullable=False),
        sa.UniqueConstraint("document_id", "version", name="uq_result_document_version"),
    )
    op.create_index("ix_results_document_id", "results", ["document_id"], unique=False)

    # 9. corrections
    op.create_table(
        "corrections",
        sa.Column("id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=64),
            sa.ForeignKey("documents.document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "result_id",
            sa.String(length=64),
            sa.ForeignKey("results.result_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=8), server_default="value", nullable=False),
        sa.Column("pointer", sa.Text(), nullable=False),
        sa.Column("node_id", sa.String(length=32), nullable=False),
        sa.Column("op", sa.String(length=16), nullable=False),
        sa.Column("old", json_type, nullable=True),
        sa.Column("new", json_type, nullable=True),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_corrections_document_id", "corrections", ["document_id"], unique=False)
    op.create_index("ix_corrections_result_id", "corrections", ["result_id"], unique=False)

    # 10. jobs
    op.create_table(
        "jobs",
        sa.Column("job_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True, unique=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_by", sa.String(length=100), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", json_type, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_jobs_claim",
        "jobs",
        ["status", "priority", "run_after", "created_at"],
        unique=False,
    )

    # 11. llm_calls
    op.create_table(
        "llm_calls",
        sa.Column("call_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("document_id", sa.String(length=64), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("node_id", sa.String(length=64), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("prompt_id", sa.String(length=64), nullable=True),
        sa.Column("tokens_in", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tokens_cached", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=8), server_default="success", nullable=False),
        sa.Column("error", json_type, nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("span_id", sa.String(length=32), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_llm_calls_user_id", "llm_calls", ["user_id"], unique=False)
    op.create_index("ix_llm_calls_started_at", "llm_calls", ["started_at"], unique=False)

    # 12. audit_events
    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.String(length=64), nullable=True),
        sa.Column("details", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
    )
    op.create_index("ix_audit_events_user_id", "audit_events", ["user_id"], unique=False)
    op.create_index("ix_audit_events_document_id", "audit_events", ["document_id"], unique=False)
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"], unique=False)

    # 13. exports
    op.create_table(
        "exports",
        sa.Column("export_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=64),
            sa.ForeignKey("documents.document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("result_id", sa.String(length=64), nullable=False),
        sa.Column("result_version", sa.Integer(), nullable=False),
        sa.Column("format", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("request", json_type, nullable=True),
        sa.Column("artifact_id", sa.String(length=64), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("error", json_type, nullable=True),
    )
    op.create_index("ix_exports_document_id", "exports", ["document_id"], unique=False)

    # 14. webhook_endpoints
    op.create_table(
        "webhook_endpoints",
        sa.Column("endpoint_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("events", json_type, nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("secret_encrypted", sa.Text(), nullable=False),
        sa.Column("secret_last4", sa.String(length=4), nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_webhook_endpoints_user_id", "webhook_endpoints", ["user_id"], unique=False)

    # 15. webhook_deliveries
    op.create_table(
        "webhook_deliveries",
        sa.Column("delivery_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "endpoint_id",
            sa.String(length=64),
            sa.ForeignKey("webhook_endpoints.endpoint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("last_error", json_type, nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("endpoint_id", "event_id", name="uq_endpoint_event"),
    )
    op.create_index(
        "ix_webhook_deliveries_endpoint_id", "webhook_deliveries", ["endpoint_id"], unique=False
    )
    op.create_index(
        "ix_webhook_deliveries_event_id", "webhook_deliveries", ["event_id"], unique=False
    )

    # 16. eval_runs
    op.create_table(
        "eval_runs",
        sa.Column("run_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("git_sha", sa.String(length=40), nullable=True),
        sa.Column("aligner", json_type, nullable=False),
        sa.Column("llm", json_type, nullable=True),
        sa.Column("iou_threshold", sa.Float(), server_default="0.5", nullable=False),
        sa.Column("aggregate", json_type, nullable=False),
        sa.Column("cases", json_type, nullable=False),
    )
    op.create_index("ix_eval_runs_dataset_id", "eval_runs", ["dataset_id"], unique=False)


def downgrade() -> None:
    op.drop_table("eval_runs")
    op.drop_table("webhook_deliveries")
    op.drop_table("webhook_endpoints")
    op.drop_table("exports")
    op.drop_table("audit_events")
    op.drop_table("llm_calls")
    op.drop_table("jobs")
    op.drop_table("corrections")
    op.drop_table("results")
    op.drop_table("artifacts")
    op.drop_table("run_nodes")
    op.drop_table("runs")
    op.drop_table("documents")
    op.drop_table("provider_credentials")
    op.drop_table("user_settings")
    op.drop_table("users")
