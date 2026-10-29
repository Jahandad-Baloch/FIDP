# FILE: packages/core/src/fidp_core/aligner/forms.py
"""Value forms for alignment: parse and compare amounts, dates, free text and identifiers.

Everything here is pure and layout-agnostic. The aligner parses both sides (the JSON value
and the text printed in the PDF) into the same form and compares those.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fidp_contracts.alignment import AmountFormatRules, DateFormatRules
from rapidfuzz import fuzz

_DEFAULT_AMOUNT_RULES = AmountFormatRules()
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_MONTH_NAMES = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_MONTHS = {
    token: i
    for i, name in enumerate(_MONTH_NAMES, start=1)
    for token in (name, name[:3], "sept" if i == 9 else name[:3])
}


# ---- text
def norm_text(text: str) -> str:
    """Casefold, strip accents and punctuation, collapse whitespace."""
    t = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", " ", t).strip()


def text_similarity(a: str, b: str) -> float:
    """0..1 similarity of two free-text strings after normalisation."""
    na, nb = norm_text(a), norm_text(b)
    return fuzz.ratio(na, nb) / 100 if na and nb else 0.0


def _compact(text: str) -> str:
    return "".join(ch for ch in norm_text(text) if ch.isalnum())


def id_similarity(a: str, b: str) -> float:
    """0..1 similarity of identifiers; spacing, dashes and mask characters are ignored."""
    ca, cb = _compact(a), _compact(b)
    if not ca or not cb:
        return 0.0
    return 1.0 if ca == cb else fuzz.ratio(ca, cb) / 100


# ---- amounts
def parse_amount(text: str, rules: AmountFormatRules | None = None) -> Decimal | None:
    """Parse printed money ("$1,300.00", "(25.00)", "25.00-", "1.234,50", "1,300.00 CR"); None if not numeric."""
    rules = rules or _DEFAULT_AMOUNT_RULES
    t = text.strip()

    # Detect accounting indicators: CR (credit), DR/DB (debit)
    is_debit = bool(re.search(r"(?i)\b(DR|DB)\b|(?<=\d)(DR|DB)\.?$", t))
    # Strip accounting indicators
    t = re.sub(r"(?i)\s*\b(CR|DR|DB)\b|\s*(?<=\d)(CR|DR|DB)\.?$", "", t).strip()

    negative = (
        (t.startswith("(") and t.endswith(")")) or t.startswith("-") or t.endswith("-") or is_debit
    )
    for sym in rules.currency_symbols:
        t = t.replace(sym, "")
    t = re.sub(r"[\s()\-+]", "", t)
    t = t.replace(".", "").replace(",", ".") if rules.decimal_comma else t.replace(",", "")
    if not _NUMBER.fullmatch(t):
        return None
    try:
        value = Decimal(t)
    except InvalidOperation:
        return None
    return -value if negative else value


def to_decimal(value: Any) -> Decimal | None:
    """Coerce a JSON value (str, int, float, Decimal) to Decimal; None if it is not numeric."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    return parse_amount(str(value))


def amounts_equal(
    a: Decimal | None, b: Decimal | None, rules: AmountFormatRules | None = None
) -> bool:
    """Equality of two amounts; statements print magnitudes, so sign is ignored by default."""
    if a is None or b is None:
        return False
    rules = rules or _DEFAULT_AMOUNT_RULES
    return abs(a) == abs(b) if rules.ignore_sign else a == b


# ---- dates
@dataclass(frozen=True)
class PartialDate:
    """A printed date that may lack its year ("Apr 24")."""

    month: int
    day: int
    year: int | None = None


_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_MON_D = re.compile(r"([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?")
_D_MON = re.compile(r"(\d{1,2})(?:st|nd|rd|th)? ([a-z]{3,9})(?: (\d{4}))?")
_NUMERIC = re.compile(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2}|\d{4}))?")


def _build(month: int, day: int, year: int | None) -> PartialDate | None:
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    if year is not None and year < 100:
        year += 2000
    return PartialDate(month, day, year)


def parse_partial_date(text: str, rules: DateFormatRules | None = None) -> PartialDate | None:
    """Parse "Apr 18, 2023", "18 Apr", "2023-04-18", "04/18/2023"; None when not a date."""
    rules = rules or DateFormatRules()
    t = re.sub(r"\s+", " ", text.replace(",", " ").replace(".", " ")).strip().casefold()
    result: PartialDate | None = None
    if m := _ISO.fullmatch(t):
        result = _build(int(m[2]), int(m[3]), int(m[1]))
    elif m := _MON_D.fullmatch(t):
        mon = _MONTHS.get(m[1])
        result = _build(mon, int(m[2]), int(m[3]) if m[3] else None) if mon else None
    elif m := _D_MON.fullmatch(t):
        mon = _MONTHS.get(m[2])
        result = _build(mon, int(m[1]), int(m[3]) if m[3] else None) if mon else None
    elif m := _NUMERIC.fullmatch(t):
        first, second = int(m[1]), int(m[2])
        day, month = (first, second) if rules.day_first else (second, first)
        if month > 12 >= day:  # unambiguous the other way round
            day, month = month, day
        result = _build(month, day, int(m[3]) if m[3] else None)
    if result is not None and result.year is None and not rules.infer_missing_year:
        return None
    return result


def to_date(value: Any) -> date | None:
    """Coerce a JSON value (ISO string, date, datetime) to a date; None if not a date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = parse_partial_date(str(value))
    if parsed is None or parsed.year is None:
        return None
    try:
        return date(parsed.year, parsed.month, parsed.day)
    except ValueError:
        return None


def date_match(printed: PartialDate | None, expected: date | None) -> tuple[bool, bool]:
    """Return (matches, year_confirmed). A date printed without a year matches on month/day."""
    if printed is None or expected is None:
        return False, False
    if (printed.month, printed.day) != (expected.month, expected.day):
        return False, False
    if printed.year is None:
        return True, False
    same_year = printed.year == expected.year
    return same_year, same_year
