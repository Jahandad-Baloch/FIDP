# FILE: packages/contracts/src/fidp_contracts/artifacts.py
"""Stored files produced or consumed by the pipeline."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from .common import Contract


class ArtifactKind(StrEnum):
    SOURCE_PDF = "source_pdf"
    LAYOUT_INDEX = "layout_index"
    EVIDENCE_TEXT = "evidence_text"  # line-marked text sent to the LLM
    EXPORT = "export"


class Artifact(Contract):
    artifact_id: str
    document_id: str
    run_id: str | None = None
    kind: ArtifactKind
    storage_uri: str
    sha256: str
    size_bytes: int
    content_type: str
    created_at: datetime
    meta: dict[str, Any] = {}
