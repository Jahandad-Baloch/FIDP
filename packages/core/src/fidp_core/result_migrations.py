# FILE: packages/core/src/fidp_core/result_migrations.py
"""Upgrade stored results when a document type's schema_version changes.
Without this, any schema edit would strand every previously saved result."""

from collections.abc import Callable

from fidp_contracts.doctypes.base import DocumentType

Migration = Callable[[dict], dict]
_REGISTRY: dict[tuple[DocumentType, str], tuple[str, Migration]] = {}


class MigrationError(RuntimeError):
    pass


def register_migration(doc_type: DocumentType, from_version: str, to_version: str):
    def deco(fn: Migration) -> Migration:
        if (doc_type, from_version) in _REGISTRY:
            raise MigrationError(f"duplicate migration for {doc_type} {from_version}")
        _REGISTRY[(doc_type, from_version)] = (to_version, fn)
        return fn

    return deco


def migrate_result(doc: dict, target_version: str) -> dict:
    """Apply the chain of migrations from doc['schema_version'] to target_version (non-mutating)."""
    doc = {**doc}
    dt, seen = DocumentType(doc["document_type"]), set()
    while doc["schema_version"] != target_version:
        step = _REGISTRY.get((dt, doc["schema_version"]))
        if step is None or doc["schema_version"] in seen:
            raise MigrationError(
                f"no migration path {dt} {doc['schema_version']} -> {target_version}"
            )
        seen.add(doc["schema_version"])
        nxt, fn = step
        doc = fn(doc)
        doc["schema_version"] = nxt
    return doc


def _clear_for_tests() -> None:
    _REGISTRY.clear()
