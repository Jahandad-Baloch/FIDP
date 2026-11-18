#!/usr/bin/env python3
# File: scripts/inspect_prompt.py
"""Reconstruct and inspect the exact prompt sent to the LLM for a given document or run.

Usage:
    uv run python scripts/inspect_prompt.py <document_id_or_run_id>
"""

from __future__ import annotations

import sys

# Ensure workspace packages are in path
# ROOT = Path(__file__).resolve().parent.parent
# sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))
from fidp_api.db.models import ArtifactRow, DocumentRow, RunRow
from fidp_api.db.session import SessionLocal
from fidp_api.pipeline.prompts import build_evidence_text, build_extraction_prompt
from fidp_api.settings import get_settings
from fidp_api.storage import LocalStorage
from fidp_contracts.artifacts import ArtifactKind
from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.layout import LayoutIndex
from sqlalchemy import or_, select


def inspect_prompt(target_id: str) -> None:
    session = SessionLocal()
    settings = get_settings()
    storage = LocalStorage(settings.storage_dir)

    try:
        # 1. Resolve Document and Run
        doc = (
            session.execute(
                select(DocumentRow).where(
                    or_(
                        DocumentRow.document_id == target_id,
                        DocumentRow.current_run_id == target_id,
                    )
                )
            )
            .scalars()
            .first()
        )

        if not doc:
            print(f"Error: No document found matching ID '{target_id}'", file=sys.stderr)
            sys.exit(1)

        run = (
            session.execute(select(RunRow).where(RunRow.run_id == doc.current_run_id))
            .scalars()
            .first()
        )

        doc_type_str = (
            doc.requested_type
            if doc.requested_type != "auto"
            else (doc.detected_type or {}).get("type", "bank_statement")
        )
        doc_type = DocumentType(doc_type_str)

        # 2. Retrieve the layout_index artifact
        art_row = (
            session.execute(
                select(ArtifactRow)
                .where(
                    ArtifactRow.document_id == doc.document_id,
                    ArtifactRow.kind == ArtifactKind.LAYOUT_INDEX.value,
                )
                .order_by(ArtifactRow.created_at.desc())
            )
            .scalars()
            .first()
        )

        if not art_row:
            print(
                f"Error: No layout_index artifact found for document '{doc.document_id}'",
                file=sys.stderr,
            )
            sys.exit(1)

        raw_json = storage.get(art_row.storage_uri)
        layout = LayoutIndex.model_validate_json(raw_json)

        # 3. Reconstruct the evidence lines exactly as node_extract built them
        evidence_lines: list[str] = []
        current_page = -1
        for ln in layout.lines:
            if ln.page != current_page:
                current_page = ln.page
                evidence_lines.append(f"\n--- Page {current_page} ---")
            evidence_lines.append(f"{ln.id}: {ln.text}")
        evidence_text = "\n".join(evidence_lines)

        # 4. Generate the exact prompts
        sys_prompt, user_prompt = build_extraction_prompt(doc_type, evidence_text)

        # 5. Display formatted output
        print("=" * 80)
        print(f" LLM PROMPT INSPECTION: Document {doc.document_id} (Run: {doc.current_run_id})")
        print(f" Model: {run.config.get('llm', {}).get('model', 'N/A') if run else 'N/A'}")
        print(f" Total Layout Lines: {len(layout.lines)} across {len(layout.pages)} page(s)")
        print("=" * 80)

        print("\n" + "─" * 30 + " SYSTEM PROMPT " + "─" * 30)
        print(sys_prompt)

        print("\n" + "─" * 30 + " USER PROMPT " + "─" * 32)
        print(user_prompt)
        print("=" * 80)

    finally:
        session.close()


if __name__ == "__main__":
    # if len(sys.argv) < 2:
    #     print("Usage: uv run python scripts/inspect_prompt.py <document_id_or_run_id>")
    #     sys.exit(1)
    # inspect_prompt(sys.argv[1])
    inspect_prompt("doc_4eff9954ca58")
