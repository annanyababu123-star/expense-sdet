"""
Tests for app/bill_extraction.py's parsing logic. Fixtures are PINNED real
Tesseract output (including its actual OCR mistakes), not idealized strings.
"""
import pytest
from app.bill_extraction import parse_bill_fields


CLEAN_CAFE_RECEIPT = (
    "CHAI POINT CAFE\n\nMG Road, Bengaluru\n\nDate: 04/07/2026 Time: 14:32\n"
    "Cappuccino Rs. 150.00\nVeg Puff Rs 60.00\nMasala Dosa Rs .120.00\n"
    "Subtotal Rs. 330.00\nGST (5%) Rs 16.50\nTOTAL: Rs.346.50\n"
    "Thank you, visit again!\n"
)

ELECTRONICS_ALT_FORMAT = (
    "SHARMA ELECTRONICS\n\nShop No. 4, Nehru Market\n04-Jul-2026 12:05 PM\n"
    "USB-C Cable Rs. 799.00\nGrand Total Rs.799.00\n"
)

# Pinned verbatim from real Tesseract output on the faded/noisy sample.
FADED_GROCERY_RECEIPT_GARBLED = (
    "\u2018APA. BAZAAR: : ea\nDate;-04/07/2026 718: 47 :\nMila Rs. 62.00\n\n"
    "Bread: RS. 45.06 ee\nEgg: (dozen) * \u2122 ::Rs 90.00 - .\n"
    "\u201cTOTAL: s..197.00.\n"
)

MISSING_TOTAL_KEYWORD = (
    "BHARAT HARDWARE STORE\n\n4 July, 2026\n\nHammer Rs 350.00\n"
    "Nails (box) Rs .120.00\nPaint Brush Rs. 180.00\nAmount Due: Rs 650.00\n"
)

UNUSUAL_DATE_NO_TIME = (
    "MODERN BOOK HOUSE\n\nPurchased on 4th July, 2026\n\n"
    "Novel - 'The Long Road\u2018 Rs .399.60\nBookmark Rs .40.00\nTOTAL: Rs.439.00\n"
)

# No total/amount-due keyword anywhere - hits the true fallback path.
NO_TOTAL_KEYWORD_WHATSOEVER = (
    "QUICK STOP DELI\n04/07/2026 09:15\nSandwich Rs.150.00\nChips Rs.30.00\nSoda Rs.40.00\n"
)


def test_clean_receipt_extracts_all_fields_with_no_warnings():
    result = parse_bill_fields(CLEAN_CAFE_RECEIPT)
    assert result.merchant_name == "CHAI POINT CAFE"
    assert result.date_parsed == "2026-07-04"
    assert result.time_raw == "14:32"
    assert result.total_amount == 346.50
    assert result.total_source == "keyword_match"
    assert result.warnings == []


def test_alt_format_handles_dashed_date_and_grand_total_wording():
    result = parse_bill_fields(ELECTRONICS_ALT_FORMAT)
    assert result.merchant_name == "SHARMA ELECTRONICS"
    assert result.date_parsed == "2026-07-04"
    assert result.time_raw == "12:05 PM"
    assert result.total_amount == 799.00
    assert result.total_source == "keyword_match"


def test_subtotal_is_never_mistaken_for_total():
    result = parse_bill_fields(CLEAN_CAFE_RECEIPT)
    assert result.total_amount == 346.50, "Parser incorrectly matched 'Subtotal' as if it were 'Total'"


def test_garbled_ocr_recovers_total_via_currency_fallback_and_flags_it():
    result = parse_bill_fields(FADED_GROCERY_RECEIPT_GARBLED)

    assert result.date_parsed == "2026-07-04"

    assert result.total_amount == 197.00
    assert result.total_source == "keyword_match_no_currency_symbol"
    assert any("currency symbol" in w.lower() for w in result.warnings)

    # Time was destroyed beyond recovery - correctly reports not found
    # rather than guessing a truncated, wrong time.
    assert result.time_raw is None
    assert "No time found on the bill" in result.warnings


def test_missing_total_keyword_but_amount_due_present():
    result = parse_bill_fields(MISSING_TOTAL_KEYWORD)
    assert result.total_amount == 650.00
    assert result.total_source == "keyword_match"


def test_true_fallback_when_no_total_keyword_exists_at_all():
    result = parse_bill_fields(NO_TOTAL_KEYWORD_WHATSOEVER)
    assert result.total_source == "fallback_max_amount"
    assert result.total_amount == 150.00  # the largest single line amount
    assert any("using the largest amount" in w.lower() for w in result.warnings)


def test_unusual_indian_style_textual_date_and_missing_time():
    result = parse_bill_fields(UNUSUAL_DATE_NO_TIME)
    assert result.date_parsed == "2026-07-04"
    assert result.time_raw is None
    assert "No time found on the bill" in result.warnings
    assert result.total_amount == 439.00


def test_day_month_ambiguous_date_prefers_indian_dd_mm_convention():
    result = parse_bill_fields("SHOP\n04/07/2026\nTOTAL: Rs.100.00\n")
    assert result.date_parsed == "2026-07-04"


def test_empty_input_does_not_crash_and_reports_no_merchant():
    result = parse_bill_fields("")
    assert result.merchant_name is None
    assert result.total_amount is None
    assert len(result.warnings) >= 1


def test_blank_leading_lines_are_skipped_to_find_merchant_name():
    text = "\n\n   \n\nACME CORP\nTOTAL: Rs.100.00\n"
    result = parse_bill_fields(text)
    assert result.merchant_name == "ACME CORP"


def test_junk_only_first_line_is_still_captured_but_flagged_unreliable():
    text = "###\nACME CORP\nTOTAL: Rs.100.00\n"
    result = parse_bill_fields(text)
    assert result.merchant_name == "###"
    assert any("unreliable" in w.lower() for w in result.warnings)


# Requires the actual Tesseract binary installed, not just the pip package.
def test_end_to_end_extraction_on_real_sample_image():
    pytest.importorskip("pytesseract")
    import os
    from app.bill_extraction import extract_bill

    image_path = os.path.join(
        os.path.dirname(__file__), "..", "assets", "sample_bills", "01_clean_cafe_receipt.png"
    )
    if not os.path.exists(image_path):
        pytest.skip("Sample bill image not found - run scripts/generate_sample_bills.py first")

    result = extract_bill(image_path)
    assert result.merchant_name == "CHAI POINT CAFE"
    assert result.total_amount == 346.50
