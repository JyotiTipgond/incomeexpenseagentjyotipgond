import os
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIRECTORY = PROJECT_ROOT / "sample_receipts"
IMAGE_WIDTH = 720
PAPER_COLOR = (255, 255, 252)
INK_COLOR = (35, 35, 35)
RULE_COLOR = (110, 110, 110)


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windows_directory = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font_names = (
        ["consolab.ttf", "arialbd.ttf", "segoeuib.ttf"]
        if bold
        else ["consola.ttf", "arial.ttf", "segoeui.ttf"]
    )
    for font_name in font_names:
        font_path = windows_directory / font_name
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def draw_centered(
    draw: ImageDraw.ImageDraw,
    text: str,
    y: int,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> None:
    bounds = draw.textbbox((0, 0), text, font=font)
    text_width = bounds[2] - bounds[0]
    draw.text(((IMAGE_WIDTH - text_width) / 2, y), text, fill=INK_COLOR, font=font)


def draw_rule(draw: ImageDraw.ImageDraw, y: int, dashed: bool = False) -> None:
    left, right = 48, IMAGE_WIDTH - 48
    if dashed:
        for x in range(left, right, 14):
            draw.line((x, y, min(x + 7, right), y), fill=RULE_COLOR, width=2)
    else:
        draw.line((left, y, right, y), fill=RULE_COLOR, width=2)


def draw_receipt(
    output_path: Path,
    store_name: str,
    receipt_number: str,
    items: list[tuple[str, str]],
    total: str,
) -> None:
    image_height = 575
    image = Image.new("RGB", (IMAGE_WIDTH, image_height), PAPER_COLOR)
    draw = ImageDraw.Draw(image)
    title_font = load_font(34, bold=True)
    heading_font = load_font(24, bold=True)
    body_font = load_font(23)
    small_font = load_font(19)

    y = 30
    draw_centered(draw, store_name, y, title_font)
    y += 52
    draw_centered(draw, "STUDENT CAMPUS", y, small_font)
    y += 38
    draw_centered(draw, "PAYMENT RECEIPT", y, heading_font)
    y += 44
    draw_rule(draw, y)
    y += 18
    draw.text((52, y), f"Receipt: {receipt_number}", fill=INK_COLOR, font=small_font)
    y += 31
    draw.text(
        (52, y),
        f"Date: {date.today().strftime('%d %b %Y')}",
        fill=INK_COLOR,
        font=small_font,
    )
    y += 39
    draw_rule(draw, y, dashed=True)
    y += 17

    for label, amount in items:
        draw.text((52, y), label, fill=INK_COLOR, font=body_font)
        amount_bounds = draw.textbbox((0, 0), amount, font=body_font)
        amount_width = amount_bounds[2] - amount_bounds[0]
        draw.text(
            (IMAGE_WIDTH - 52 - amount_width, y),
            amount,
            fill=INK_COLOR,
            font=body_font,
        )
        y += 39

    draw_rule(draw, y, dashed=True)
    y += 18
    draw.text((52, y), "TOTAL", fill=INK_COLOR, font=heading_font)
    total_bounds = draw.textbbox((0, 0), total, font=heading_font)
    total_width = total_bounds[2] - total_bounds[0]
    draw.text(
        (IMAGE_WIDTH - 52 - total_width, y),
        total,
        fill=INK_COLOR,
        font=heading_font,
    )
    y += 48
    draw_rule(draw, y)
    y += 19
    draw_centered(draw, "Thank you!", y, small_font)
    draw_centered(draw, "Please visit again.", y + 28, small_font)

    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=True)


def main() -> None:
    draw_receipt(
        OUTPUT_DIRECTORY / "lunch_receipt.png",
        "CAFE SPICE CANTEEN",
        "CS-1024",
        [
            ("Masala Dosa", "Rs. 150.00"),
            ("Filter Coffee", "Rs. 60.00"),
            ("GST", "Rs. 40.00"),
        ],
        "Rs. 250.00",
    )
    draw_receipt(
        OUTPUT_DIRECTORY / "bookstore_receipt.png",
        "CAMPUS BOOKSHOP",
        "CB-2048",
        [
            ("Hands-On Agentic AI", "Rs. 690.00"),
            ("Spiral Notebook", "Rs. 160.00"),
        ],
        "Rs. 850.00",
    )
    print(f"Sample receipts saved in {OUTPUT_DIRECTORY}")


if __name__ == "__main__":
    main()
