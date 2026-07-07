"""
Bill/invoice extraction: OCR (ocr_image_to_text) + structured field parsing
(parse_bill_fields). Kept separate so the parsing logic can be unit tested
with plain strings, without depending on Tesseract being installed.
"""
import re
import datetime
from dataclasses import dataclass, field

try:
    import pytesseract
    from PIL import Image
except ImportError:  # pragma: no cover
    pytesseract = None
    Image = None


@dataclass
class BillExtractionResult:
    merchant_name: str | None
    date_raw: str | None
    date_parsed: str | None  # ISO format if we could validate it, else None
    time_raw: str | None
    total_amount: float | None
    total_source: str | None  # "keyword_match" or "fallback_max_amount" or None
    warnings: list = field(default_factory=list)
    raw_text: str = ""


# Currency: ₹ / Rs. / INR, decimal part optional (whole-rupee amounts are common).
AMOUNT_RE = re.compile(r"(?:\u20b9|Rs\.?|INR)\s*([\d,]+(?:\.\d{1,2})?)")

# DD/MM/YYYY primary. Accepts out-of-range values (e.g. month=97) as raw
# text so they can be flagged as invalid rather than silently dropped.
DATE_NUMERIC_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")

# Textual dates: "04-Jul-2026", "4th July, 2026" (Indian), "July 4th, 2026" (US).
DATE_MONTH_NAME_RE = re.compile(
    r"\b(\d{1,2}[-\s][A-Za-z]{3,9}[-\s]\d{4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}"
    r"|[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b"
)

TIME_RE = re.compile(r"\b(\d{1,2})\s*:\s*(\d{2})\s*(AM|PM|am|pm)?\b")

# Whole-word match so "Subtotal" never matches "total".
TOTAL_KEYWORDS = [r"\bgrand total\b", r"\btotal due\b", r"\bamount due\b", r"(?<!sub)\btotal\b"]
TOTAL_KEYWORD_RE = re.compile("|".join(TOTAL_KEYWORDS), re.IGNORECASE)

# Fallback when the currency symbol itself got OCR-corrupted - only used
# inside a line already confirmed to contain a total keyword.
BARE_AMOUNT_RE = re.compile(r"([\d,]+(?:\.\d{1,2})?)")

# Guards against "Total items: 12.5 kg" being mistaken for a money total.
NON_CURRENCY_UNIT_RE = re.compile(
    r"\b(kg|kgs|gm|gms|items?|qty|pcs?|units?|nos?|ltr|litres?|km|kms|hrs?|hours?|days?|%|percent)\b",
    re.IGNORECASE,
)


def ocr_image_to_text(image_path: str) -> str:
    """Runs Tesseract OCR. Uses --psm 6 (uniform text block) - Tesseract's
    default page segmentation scrambled receipt line order in testing."""
    if pytesseract is None:
        raise RuntimeError("pytesseract/Pillow not installed - run `pip install pytesseract pillow`")
    image = Image.open(image_path)
    return pytesseract.image_to_string(image, config="--psm 6")


def _extract_merchant_name(lines: list) -> str | None:
    for line in lines:
        stripped = line.strip()
        if stripped:
            return stripped
    return None


def _extract_date(text: str) -> tuple:
    """Returns (raw_date_string, iso_date_or_None, warning_or_None).
    DD/MM/YYYY tried first, MM/DD as fallback."""
    match = DATE_NUMERIC_RE.search(text)
    if match:
        raw = match.group(0)
        a, b, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        for day, month in [(a, b), (b, a)]:
            try:
                parsed = datetime.date(year, month, day)
                return raw, parsed.isoformat(), None
            except ValueError:
                continue
        return raw, None, f"Date '{raw}' found but is not a valid calendar date - likely an OCR misread"

    match = DATE_MONTH_NAME_RE.search(text)
    if match:
        raw = match.group(0)
        cleaned = raw.replace("st,", ",").replace("nd,", ",").replace("rd,", ",").replace("th,", ",")
        cleaned = cleaned.replace("st ", " ").replace("nd ", " ").replace("rd ", " ").replace("th ", " ")
        for fmt in ("%d-%b-%Y", "%d %B, %Y", "%d %B %Y", "%d %b, %Y", "%d %b %Y",
                    "%B %d, %Y", "%B %d %Y", "%b %d, %Y"):
            try:
                parsed = datetime.datetime.strptime(cleaned, fmt).date()
                return raw, parsed.isoformat(), None
            except ValueError:
                continue
        return raw, None, f"Date '{raw}' found but could not be normalized to a standard format"

    return None, None, "No date found on the bill"


def _extract_time(text: str) -> tuple:
    for match in TIME_RE.finditer(text):
        start = match.start()
        preceding = text[max(0, start - 6):start]
        # Skip false positives like a garbled "Rs.4.80" -> "Rs.4:80".
        if re.search(r"(\u20b9|Rs\.?|INR)\s*$", preceding, re.IGNORECASE):
            continue
        hour, minute, meridiem = match.group(1), match.group(2), match.group(3)
        raw = f"{hour}:{minute}" + (f" {meridiem.upper()}" if meridiem else "")
        return raw, None
    return None, "No time found on the bill"


def _extract_total(text: str, lines: list) -> tuple:
    """Returns (amount_or_None, source, warning_or_None)."""
    keyword_lines = [line for line in lines if TOTAL_KEYWORD_RE.search(line)]

    # Strong match first, across ALL keyword lines, so an early false
    # positive (e.g. "Total items: 12.5 kg") can't preempt a real total
    # found later in the document.
    for line in keyword_lines:
        amount_match = AMOUNT_RE.search(line)
        if amount_match:
            return float(amount_match.group(1).replace(",", "")), "keyword_match", None

    # Weak fallback: currency symbol itself was OCR-corrupted.
    for line in keyword_lines:
        if NON_CURRENCY_UNIT_RE.search(line):
            continue
        bare_match = BARE_AMOUNT_RE.search(line)
        if bare_match:
            return float(bare_match.group(1).replace(",", "")), "keyword_match_no_currency_symbol", (
                "Found a total amount but couldn't confirm a currency symbol next to it "
                "(likely OCR noise) - please verify this is the correct amount."
            )

    # No recognizable total line at all - use the largest amount found.
    all_amounts = [float(m.group(1).replace(",", "")) for m in AMOUNT_RE.finditer(text)]
    if all_amounts:
        return max(all_amounts), "fallback_max_amount", (
            "No 'total'/'amount due' line found - using the largest amount "
            "on the bill as an estimate. Please verify manually."
        )

    return None, None, "No amounts found on the bill at all"


def parse_bill_fields(raw_text: str) -> BillExtractionResult:
    """Pure function: raw OCR text in, structured result out. No I/O."""
    lines = [l for l in raw_text.splitlines()]
    warnings = []

    merchant = _extract_merchant_name(lines)
    if merchant is None:
        warnings.append("Could not identify a merchant name (bill appears empty)")
    elif sum(c.isalpha() for c in merchant) < max(3, len(merchant) * 0.4):
        warnings.append(f"Merchant name '{merchant}' looks unreliable - possible OCR noise")

    date_raw, date_iso, date_warning = _extract_date(raw_text)
    if date_warning:
        warnings.append(date_warning)

    time_raw, time_warning = _extract_time(raw_text)
    if time_warning:
        warnings.append(time_warning)

    total, total_source, total_warning = _extract_total(raw_text, lines)
    if total_warning:
        warnings.append(total_warning)

    return BillExtractionResult(
        merchant_name=merchant,
        date_raw=date_raw,
        date_parsed=date_iso,
        time_raw=time_raw,
        total_amount=total,
        total_source=total_source,
        warnings=warnings,
        raw_text=raw_text,
    )


def extract_bill(image_path: str) -> BillExtractionResult:
    """End-to-end: image file -> structured, validated fields."""
    try:
        raw_text = ocr_image_to_text(image_path)
    except Exception as e:
        return BillExtractionResult(
            merchant_name=None, date_raw=None, date_parsed=None, time_raw=None,
            total_amount=None, total_source=None,
            warnings=[f"Could not read image: {e}"], raw_text="",
        )
    return parse_bill_fields(raw_text)
