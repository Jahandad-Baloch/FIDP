# FILE: packages/core/src/fidp_core/doctypes/__init__.py
"""Document-type plugins. To add a type: new module here, one line in `_PLUGINS`."""

from types import ModuleType

from fidp_contracts.alignment import LayoutProfile
from fidp_contracts.doctypes.base import DocumentType, DocumentTypeDescriptor
from fidp_contracts.doctypes.registry import EXTRACTION_MODELS

from . import bank_statement, invoice
from .bank_statement import BANK_STATEMENT_PROFILE
from .exports import DEFAULT_EXPORT_MAPPINGS
from .invoice import INVOICE_PROFILE

_PLUGINS: dict[DocumentType, ModuleType] = {
    DocumentType.BANK_STATEMENT: bank_statement,
    DocumentType.INVOICE: invoice,
}
_LABELS = {DocumentType.BANK_STATEMENT: "Bank statement", DocumentType.INVOICE: "Invoice"}

PROFILES: dict[DocumentType, LayoutProfile] = {
    DocumentType.BANK_STATEMENT: BANK_STATEMENT_PROFILE,
    DocumentType.INVOICE: INVOICE_PROFILE,
}


def get_profile(doc_type: DocumentType) -> LayoutProfile:
    """Alignment profile for `doc_type`."""
    return PROFILES[doc_type]


def build_descriptor(doc_type: DocumentType) -> DocumentTypeDescriptor:
    """The descriptor the frontend uses so it never hard-codes a document type."""
    plugin = _PLUGINS[doc_type]
    return DocumentTypeDescriptor(
        type=doc_type,
        label=_LABELS[doc_type],
        schema_version=plugin.SCHEMA_VERSION,
        json_schema=EXTRACTION_MODELS[doc_type].model_json_schema(),
        entity_arrays=plugin.ENTITY_ARRAYS,
        field_labels=plugin.FIELD_LABELS,
        validation_rules=plugin.VALIDATION_RULES,
        pipeline_id=plugin.PIPELINE_ID,
    )


__all__ = [
    "BANK_STATEMENT_PROFILE",
    "DEFAULT_EXPORT_MAPPINGS",
    "INVOICE_PROFILE",
    "PROFILES",
    "build_descriptor",
    "get_profile",
]
