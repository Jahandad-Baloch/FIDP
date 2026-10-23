# FILE: packages/contracts/src/fidp_contracts/doctypes/__init__.py
"""Document-type plugin contracts. Concrete payloads are imported from their own modules
(doctypes.bank_statement, doctypes.invoice, doctypes.registry) to avoid a cycle with results."""

from .base import (
    DocumentType,
    DocumentTypeChoice,
    DocumentTypeDescriptor,
    EntityArray,
    ValidationRuleDescriptor,
)

__all__ = [
    "DocumentType",
    "DocumentTypeChoice",
    "DocumentTypeDescriptor",
    "EntityArray",
    "ValidationRuleDescriptor",
]
