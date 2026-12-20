"""Numbering for the packaged New Year souvenir artwork."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

_FONT = Path(__file__).resolve().parents[1] / "assets/fonts/NotoSans-Bold.ttf"


def numbered_ornament(path: Path, serial: int, *, font_path: Path = _FONT) -> Image.Image:
    """Apply the saved souvenir serial to its blank center band."""
    if serial < 1:
        raise ValueError("ornament serial must be positive")
    with Image.open(path, formats=["PNG"]) as source:
        image = source.convert("RGBA")
    size = image.width // 12
    font = ImageFont.truetype(font_path, size)
    text = str(serial)
    width = image.width // 3
    if (length := font.getlength(text)) > width:
        font = ImageFont.truetype(font_path, max(1, int(size * width / length)))
    ImageDraw.Draw(image).text(
        (image.width // 2, image.height * 7 // 12), text, fill="#282035", font=font, anchor="mm"
    )
    return image
