# Adding a New Document Type to FIDP (Developer Guide)

The Financial Intelligent Document Processing (FIDP) platform uses a **zero-core-modification plugin architecture**. Adding a new document type (e.g., `purchase_order`, `tax_form`, `utility_bill`, `receipt`) requires **no changes** to the core LangGraph runner, the alignment engine, or the frontend Monaco workspace.

---

## Plugin Architecture Overview
```
┌────────────────────────────────────────┐
                  │ fidp_contracts (Wire & JSON Schemas)   │
                  │  • DocumentType enum                   │
                  │  • Extraction payload & Result model   │
                  └──────────────────┬─────────────────────┘
                                     │
                  ┌──────────────────┴─────────────────────┐
                  │ fidp_core.doctypes.<type>              │
                  │  • LayoutProfile & Bindings            │
                  │  • Validation checks                   │
                  │  • Export column mappings              │
                  │  • Document descriptor                 │
                  └──────────────────┬─────────────────────┘
                                     │
            ┌────────────────────────┴───────────────┐
            ▼                                        ▼
    ┌───────────────────────────┐ ┌───────────────────────────┐
    │ fidp_api (Backend)        │ │ fidp_web (Frontend)       │
    │ • LLM Extraction Prompts  │ │ • Dynamic field labels    │
    │ • Multi-sheet CSV/XLSX    │ │ • Highlight synchronizer  │
    └───────────────────────────┘ └───────────────────────────┘
```

---

## Step-by-Step Implementation Guide

### Step 1: Register Wire Models in `fidp_contracts`

1. Open `packages/contracts/src/fidp_contracts/doctypes/base.py` and add the new enum member:
```python
class DocumentType(StrEnum):
    BANK_STATEMENT = "bank_statement"
    INVOICE = "invoice"
    PURCHASE_ORDER = "purchase_order"  # <--- Add here
```

2. Create packages/contracts/src/fidp_contracts/doctypes/purchase_order.py:
```
from decimal import Decimal
from typing import Literal
from fidp_contracts.common import Contract
from fidp_contracts.results import ExtractionResult
from .base import DocumentType

class PurchaseOrderItem(Contract):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    total_price: Decimal | None = None

class PurchaseOrderExtraction(Contract):
    po_number: str | None = None
    vendor_name: str | None = None
    total_amount: Decimal | None = None
    items: list[PurchaseOrderItem] = []

class PurchaseOrderResult(
    ExtractionResult[PurchaseOrderExtraction, Literal[DocumentType.PURCHASE_ORDER]]
    ):
    document_type: Literal[DocumentType.PURCHASE_ORDER] = DocumentType.PURCHASE_ORDER
```

3. Register in packages/contracts/src/fidp_contracts/doctypes/registry.py:
```python
EXTRACTION_MODELS[DocumentType.PURCHASE_ORDER] = PurchaseOrderExtraction
RESULT_MODELS[DocumentType.PURCHASE_ORDER] = PurchaseOrderResult
```

Synchronize schemas:
```bash
uv run python scripts/export_json_schema.py build/contracts.schema.json
npx json-schema-to-typescript -i build/contracts.schema.json -o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
```

### Step 2: Implement Domain Logic in fidp_core
1. Copy packages/core/src/fidp_core/doctypes/_template/ to packages/core/src/fidp_core/doctypes/purchase_order/.

2. Define the LayoutProfile with scalar and array bindings in profile.py.

3. Implement arithmetic validation checks in validation.py.

4. Register the plugin module in packages/core/src/fidp_core/doctypes/__init__.py:
```python
from . import purchase_order

_PLUGINS[DocumentType.PURCHASE_ORDER] = purchase_order
PROFILES[DocumentType.PURCHASE_ORDER] = purchase_order.PO_PROFILE
```

### Step 3: Configure Prompts & Exports
1. In apps/api/src/fidp_api/pipeline/nodes.py, add prompt generation for the new type inside _build_extraction_prompt.

2. In packages/core/src/fidp_core/doctypes/exports.py, register the DEFAULT_EXPORT_MAPPINGS[DocumentType.PURCHASE_ORDER].

### Step 4: Verification and Benchmarking
1. Build a synthetic generator in eval/src/fidp_eval/synthetic/purchase_order.py.

2. Run the benchmark to verify alignment precision:
```python
uv run python -m fidp_eval eval/datasets/purchase_order_gold.json --iou 0.5
```




