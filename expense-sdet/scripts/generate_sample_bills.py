"""
Generates synthetic receipt images for the bill-upload demo.

These aren't just placeholder images - each one is deliberately built to
stress a different part of the extraction/validation logic, the same way
the fuzzing test cases were deliberately varied inputs rather than random
noise. Run once to (re)generate assets/sample_bills/.
"""
import os
import random
from PIL import Image, ImageDraw, ImageFont, ImageFilter

_FONT_CANDIDATES = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"),
    (r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\consolab.ttf"),
    (r"C:\Windows\Fonts\cour.ttf", r"C:\Windows\Fonts\courbd.ttf"),
    ("/System/Library/Fonts/Supplemental/Courier New.ttf",
     "/System/Library/Fonts/Supplemental/Courier New Bold.ttf"),
]

FONT_PATH = None
FONT_BOLD_PATH = None
for regular, bold in _FONT_CANDIDATES:
    if os.path.exists(regular):
        FONT_PATH, FONT_BOLD_PATH = regular, bold
        break

OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "assets", "sample_bills")

def render_receipt(lines, filename, width=420, noisy=False, low_contrast=False, skew=False):
    """lines: list of (text, is_bold) tuples, rendered top to bottom."""
    line_height = 26
    height = 60 + line_height * len(lines) + 40
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    if FONT_PATH:
        font_regular = ImageFont.truetype(FONT_PATH, 16)
        font_bold = ImageFont.truetype(FONT_BOLD_PATH, 16)
    else:
        font_regular = ImageFont.load_default()
        font_bold = ImageFont.load_default()
        
    y = 30
    for text, is_bold in lines:
        font = font_bold if is_bold else font_regular
        draw.text((20, y), text, font=font, fill="black")
        y += line_height

    if skew:
        img = img.rotate(random.uniform(-3, 3), fillcolor="white", expand=True)

    if low_contrast:
        # Simulate a faded thermal-printer receipt
        pixels = img.load()
        for x in range(img.width):
            for yy in range(img.height):
                r, g, b = pixels[x, yy]
                pixels[x, yy] = (
                    int(r + (255 - r) * 0.45),
                    int(g + (255 - g) * 0.45),
                    int(b + (255 - b) * 0.45),
                )

    if noisy:
        img = img.filter(ImageFilter.GaussianBlur(radius=1.1))
        pixels = img.load()
        for _ in range(int(width * height * 0.02)):
            x = random.randint(0, img.width - 1)
            yy = random.randint(0, img.height - 1)
            pixels[x, yy] = (random.randint(0, 255),) * 3

    out_path = os.path.join(OUT_DIR, filename)
    img.save(out_path)
    print(f"wrote {out_path}")


os.makedirs(OUT_DIR, exist_ok=True)

# 1. Clean receipt, standard format - the "should just work" baseline
render_receipt(
    [
        ("CHAI POINT CAFE", True),
        ("MG Road, Bengaluru", False),
        ("Date: 04/07/2026   Time: 14:32", False),
        ("", False),
        ("Cappuccino          Rs.150.00", False),
        ("Veg Puff            Rs.60.00", False),
        ("Masala Dosa         Rs.120.00", False),
        ("", False),
        ("Subtotal           Rs.330.00", False),
        ("GST (5%)            Rs.16.50", False),
        ("TOTAL:             Rs.346.50", True),
        ("", False),
        ("Thank you, visit again!", False),
    ],
    "01_clean_cafe_receipt.png",
)

# 2. Different date format and "Grand Total" wording instead of "TOTAL"
render_receipt(
    [
        ("SHARMA ELECTRONICS", True),
        ("Shop No. 4, Nehru Market", False),
        ("04-Jul-2026   12:05 PM", False),
        ("", False),
        ("USB-C Cable        Rs.799.00", False),
        ("", False),
        ("Grand Total        Rs.799.00", True),
    ],
    "02_electronics_altformat.png",
)

# 3. Low-contrast, blurry, noisy - simulates a faded thermal-paper scan.
# Tests whether the parser flags low-confidence extraction instead of
# silently returning garbage.
render_receipt(
    [
        ("APNA BAZAAR", True),
        ("Date: 04/07/2026 18:47", False),
        ("Milk 1L          Rs.62.00", False),
        ("Bread            Rs.45.00", False),
        ("Eggs (dozen)     Rs.90.00", False),
        ("TOTAL:          Rs.197.00", True),
    ],
    "03_faded_grocery_receipt.png",
    noisy=True,
    low_contrast=True,
)

# 4. No "TOTAL" keyword at all - only itemized prices. Tests the fallback
# logic (largest amount on the receipt) and should raise a validation
# warning that no explicit total line was found.
render_receipt(
    [
        ("BHARAT HARDWARE STORE", True),
        ("4 July, 2026", False),
        ("Hammer              Rs.350.00", False),
        ("Nails (box)         Rs.120.00", False),
        ("Paint Brush         Rs.180.00", False),
        ("Amount Due:         Rs.650.00", False),
    ],
    "04_missing_total_keyword.png",
)

# 5. Unusual date phrasing (day-first, Indian style), no time at all, slight
# skew - tests date-parsing robustness and graceful handling of a
# genuinely missing field.
render_receipt(
    [
        ("MODERN BOOK HOUSE", True),
        ("Purchased on 4th July, 2026", False),
        ("", False),
        ("Novel - 'The Long Road'   Rs.399.00", False),
        ("Bookmark                   Rs.40.00", False),
        ("", False),
        ("TOTAL: Rs.439.00", True),
    ],
    "05_unusual_date_no_time.png",
    skew=True,
)

print("\nAll 5 sample receipts generated.")
