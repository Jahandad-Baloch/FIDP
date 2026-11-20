## File: apps/api/src/fidp_api/pipeline/prompts.py
"""Shared prompt and layout-evidence construction for realtime and batch LLM extraction."""

from fidp_contracts.doctypes.base import DocumentType
from fidp_contracts.layout import LayoutIndex


def build_evidence_text(layout: LayoutIndex) -> str:
    """Compile layout lines across all pages with page demarcations and segment separators."""
    smap = {s.id: s for s in layout.segments}
    evidence_lines: list[str] = []
    current_page = -1

    for ln in layout.lines:
        if ln.region in ("furniture", "margin"):
            continue

        stripped_text = ln.text.strip()
        if not stripped_text or stripped_text in ("----", "|", "-", "--", "—", "_"):
            continue

        if ln.page != current_page:
            current_page = ln.page
            evidence_lines.append(f"\n--- Page {current_page} ---")

        line_segs = [smap[sid] for sid in ln.seg_ids if sid in smap]
        if len(line_segs) > 1:
            formatted_text = "  |  ".join(s.text for s in line_segs if s.text.strip())
        else:
            formatted_text = ln.text

        evidence_lines.append(f"{ln.id}: {formatted_text}")

    return "\n".join(evidence_lines)


def build_extraction_prompt(doc_type: DocumentType, evidence_text: str) -> tuple[str, str]:
    """Generate specialized system instructions and structured user prompt."""
    if doc_type == DocumentType.INVOICE:
        sys_prompt = (
            "You are an expert financial document extraction engine. "
            "Extract structured invoice fields exactly as printed.\n"
            "Rules:\n"
            "1. Currency must be an ISO-4217 3-letter code (e.g. 'CAD', 'USD', 'EUR', 'GBP').\n"
            "2. Extract every line item with description, quantity, unit_price, and amount.\n"
            "3. Dates must be formatted as YYYY-MM-DD.\n"
            "4. Return clean numeric values as strings without currency signs.\n"
            "5. You may optionally provide an 'evidence' dictionary mapping JSON pointers to layout line IDs."
        )
        user_prompt = (
            f"Extract all invoice details from the marked layout lines below.\n"
            f"Layout Lines:\n{evidence_text}\n\n"
            f"Output must be valid JSON matching the invoice schema."
        )
        return sys_prompt, user_prompt

    sys_prompt = (
        "You are an expert financial document extraction engine. "
        "Extract bank statement transactions and summary figures accurately.\n"
        "Rules:\n"
        "1. Extract opening_balance and closing_balance into the top-level fields only.\n"
        "2. IMPORTANT: Do NOT include 'Opening Balance' or 'Closing Balance' summary lines as items in the 'transactions' array.\n"
        "3. Every transaction in the 'transactions' array MUST be a real transaction with either a positive 'withdrawal' or 'deposit'. "
        "Leave the other field null (e.g., if withdrawal exists, deposit must be null, NOT 0.00).\n"
        "4. Mask account numbers by replacing all but the last 4 digits with asterisks (e.g. '***3468' or '****4682').\n"
        "5. Format all dates as YYYY-MM-DD and numbers as strings without currency signs.\n"
        "6. ARITHMETIC BALANCE CHECK: For every transaction line, check the previous balance. "
        "If (Previous Balance + Amount == Current Balance), the transaction is a DEPOSIT. "
        "If (Previous Balance - Amount == Current Balance), the transaction is a WITHDRAWAL.\n"
        "7. Return the JSON object matching the BankStatementExtraction schema."
    )
    user_prompt = (
        f"Extract bank statement details from the layout lines below.\n"
        f"Layout Lines:\n{evidence_text}\n"
    )
    return sys_prompt, user_prompt


def build_extraction_prompt_v1(doc_type: DocumentType, evidence_text: str) -> tuple[str, str]:
    """Generates specialized system instructions and structured prompt."""
    if doc_type == DocumentType.INVOICE:
        sys_prompt = (
            "You are an expert financial document extraction engine. "
            "Extract structured invoice fields exactly as printed.\n"
            "Rules:\n"
            "1. Currency must be an ISO-4217 3-letter code (e.g. 'CAD', 'USD', 'EUR', 'GBP').\n"
            "2. Extract every line item with description, quantity, unit_price, and amount.\n"
            "3. Dates must be formatted as YYYY-MM-DD.\n"
            "4. Return clean numeric values as strings without currency signs.\n"
            "5. You may optionally provide an 'evidence' dictionary mapping JSON pointers to layout line IDs."
        )
        user_prompt = (
            f"Extract all invoice details from the marked layout lines below.\n"
            f"Layout Lines:\n{evidence_text}\n\n"
            f"Output must be valid JSON matching the invoice schema."
        )
        return sys_prompt, user_prompt

    # Bank statement prompt
    sys_prompt = (
        "You are an expert financial document extraction engine. "
        "Extract bank statement transactions and summary figures accurately.\n"
        "Rules:\n"
        "1. Extract opening_balance and closing_balance into the top-level fields only.\n"
        "2. IMPORTANT: Do NOT include 'Opening Balance' or 'Closing Balance' summary lines as items in the 'transactions' array.\n"
        "3. Every transaction in the 'transactions' array MUST be a real transaction with either a positive 'withdrawal' or 'deposit'. "
        "Leave the other field null (e.g., if withdrawal exists, deposit must be null, NOT 0.00).\n"
        "4. Mask account numbers by replacing all but the last 4 digits with asterisks (e.g. '***3468' or '****4682').\n"
        "5. Format all dates as YYYY-MM-DD and numbers as strings without currency signs.\n"
        "6. ARITHMETIC BALANCE CHECK: For every transaction line, check the previous balance. "
        "If (Previous Balance + Amount == Current Balance), the transaction is a DEPOSIT. "
        "If (Previous Balance - Amount == Current Balance), the transaction is a WITHDRAWAL.\n"
        "7. Return the JSON object matching the BankStatementExtraction schema."
    )

    user_prompt = (
        f"Extract bank statement details from the layout lines below.\n"
        f"Layout Lines:\n{evidence_text}\n"
    )

    return sys_prompt, user_prompt


def compile_evidence_text(layout) -> str:
    # Compile layout lines across all pages with page demarcations
    # Build segment lookup for separating side-by-side blocks
    smap = {s.id: s for s in layout.segments}

    evidence_lines: list[str] = []
    current_page = -1

    for ln in layout.lines:
        # 1. Skip furniture lines (footers, page numbers) and margin barcodes
        if ln.region in ("furniture", "margin"):
            continue

        # 2. Skip pure line separator noise (----, |, etc.)
        stripped_text = ln.text.strip()
        if not stripped_text or stripped_text in ("----", "|", "-", "--", "—", "_"):
            continue

        if ln.page != current_page:
            current_page = ln.page
            evidence_lines.append(f"\n--- Page {current_page} ---")

        # 3. Format side-by-side segments with ' | ' delimiter to prevent column text collision
        line_segs = [smap[sid] for sid in ln.seg_ids if sid in smap]
        if len(line_segs) > 1:
            formatted_text = "  |  ".join(s.text for s in line_segs if s.text.strip())
        else:
            formatted_text = ln.text

        evidence_lines.append(f"{ln.id}: {formatted_text}")

    evidence_text = "\n".join(evidence_lines)
    return evidence_text
