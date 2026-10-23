# FILE: packages/contracts/src/fidp_contracts/doctypes/registry.py
"""Payload registry. To add a document type: new module here + one registry line."""

from typing import Annotated, Any

from pydantic import BaseModel, Field

from ..results import ExtractionResult
from .bank_statement import BankStatementExtraction, BankStatementResult
from .base import DocumentType
from .invoice import InvoiceExtraction, InvoiceResult

EXTRACTION_MODELS: dict[DocumentType, type[BaseModel]] = {
    DocumentType.BANK_STATEMENT: BankStatementExtraction,
    DocumentType.INVOICE: InvoiceExtraction,
}
RESULT_MODELS: dict[DocumentType, type[ExtractionResult[Any, Any]]] = {
    DocumentType.BANK_STATEMENT: BankStatementResult,
    DocumentType.INVOICE: InvoiceResult,
}
AnyResult = Annotated[BankStatementResult | InvoiceResult, Field(discriminator="document_type")]
