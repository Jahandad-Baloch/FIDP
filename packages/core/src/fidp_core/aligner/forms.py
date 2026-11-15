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
_MASK_CHARS = re.compile(r"[*•]+|x{3,}", re.IGNORECASE)
_MONEY_LIKE = re.compile(r"[$€£¥]|\.\d{2}\b")
_URL_OR_EMAIL = re.compile(
    r"^(?:https?://)?(?:[a-z0-9-]+\.)+([a-z]{2,})(?:[:/?#].*)?$",
    re.IGNORECASE,
)
_COMMON_SUBDOMAINS = {"www", "online", "my", "login", "portal", "banking", "secure", "mail"}
_COMMON_TLDS = {"com", "ca", "org", "net", "io", "co", "uk", "us", "de", "fr", "bank"}


# ---- text
def domain_text_similarity(target: str, token: str) -> float | None:
    """If `token` is a URL/email (e.g. 'www.scotiabank.com'), check if `target` matches its domain core."""
    t = token.strip()
    if "@" in t:
        t = t.split("@", 1)[1]
    if not _URL_OR_EMAIL.match(t):
        return None

    # Strip scheme and path, isolate host labels
    host = re.sub(r"^https?://", "", t, flags=re.IGNORECASE).split("/", 1)[0].split(":", 1)[0]
    labels = [p.lower() for p in host.split(".") if p]
    core = [p for p in labels if p not in _COMMON_SUBDOMAINS and p not in _COMMON_TLDS]
    if not core:
        return None

    target_compact = _compact(target)
    if len(target_compact) < 4:
        return None

    if target_compact == "".join(core) or target_compact in core:
        return 0.97
    return None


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


def has_mask(text: str) -> bool:
    """True when the identifier contains masking tokens (e.g. '****', '***', 'XXXX')."""
    return bool(_MASK_CHARS.search(text))


def _masked_id_match(masked: str, plain: str) -> bool:
    """Check whether `plain` is an unmasked match for `masked` (e.g. '****4682' vs '00026 02746 82')."""
    if _MONEY_LIKE.search(plain):
        return False

    # Normalize while preserving mask runs as a '\x00' wildcard sentinel
    normed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", masked).casefold())
    normed = "".join(ch for ch in normed if not unicodedata.combining(ch))
    sentinel_str = _MASK_CHARS.sub("\x00", normed)
    pattern_str = re.sub(
        r"\x00+", "\x00", "".join(ch for ch in sentinel_str if ch.isalnum() or ch == "\x00")
    )

    visible = pattern_str.replace("\x00", "")
    # Require >= 3 visible characters so short trailing digits don't cause false positives
    if len(visible) < 3:
        return False

    cp = _compact(plain)
    if len(cp) <= len(visible):
        return False

    # If the visible identifier is purely numeric (e.g. '4682'), reject candidates
    # containing multi-letter alphabetic prose tokens (e.g. 'OTTAWA', 'ON').
    if visible.isdigit():
        tokens = [t for t in plain.split() if not _MASK_CHARS.fullmatch(t)]
        if any(tok.isalpha() and len(tok) >= 2 for tok in tokens):
            return False

    regex_parts = [re.escape(part) for part in pattern_str.split("\x00")]
    rx = "^" + ".+".join(regex_parts) + "$"
    return re.fullmatch(rx, cp) is not None


def id_similarity(a: str, b: str) -> float:
    """0..1 similarity of identifiers; spacing, dashes and mask characters are handled."""
    ca, cb = _compact(a), _compact(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 1.0

    # If exactly one side is masked, evaluate wildcard pattern match
    a_masked, b_masked = has_mask(a), has_mask(b)
    if a_masked and not b_masked and _masked_id_match(a, b):
        return 1.0
    if b_masked and not a_masked and _masked_id_match(b, a):
        return 1.0

    return fuzz.ratio(ca, cb) / 100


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
