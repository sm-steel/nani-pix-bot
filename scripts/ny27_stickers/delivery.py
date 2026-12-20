"""Build review and delivery artifacts from the validated sticker batch."""

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image, ImageDraw, ImageFont

from .art import read_batch, validate_batch
from .manifest import ROOT, SOURCE, Sticker

FONT = ROOT / "src/nani_pix_bot/assets/fonts/NotoSans-Bold.ttf"
CELL_WIDTH = 232
CELL_HEIGHT = 136
COLUMNS = 4
THEMES = ("#f4f6f9", "#222e3d")
OWNER_FILES = ("manifest.json", "owner-checklist.md")


def _draw_row(sheet: Image.Image, x: int, y: int, image: Image.Image) -> None:
    preview = image.copy()
    preview.thumbnail((96, 96), Image.Resampling.LANCZOS)
    for column, background in enumerate(THEMES):
        tile = Image.new("RGBA", (104, 104), background)
        tile.alpha_composite(
            preview, ((tile.width - preview.width) // 2, (tile.height - preview.height) // 2)
        )
        sheet.paste(tile.convert("RGB"), (x + 8 + column * 106, y))


def contact_sheet(stickers: list[Sticker], images: dict[str, Image.Image]) -> bytes:
    """Render the numbered batch at chat scale over light and dark tiles."""
    rows = (len(stickers) + COLUMNS - 1) // COLUMNS
    sheet = Image.new("RGB", (CELL_WIDTH * COLUMNS, CELL_HEIGHT * rows), "#d8dfe8")
    text = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(FONT), 15)
    for index, sticker in enumerate(stickers):
        row, column = divmod(index, COLUMNS)
        x, y = column * CELL_WIDTH, row * CELL_HEIGHT
        number = Path(sticker["file"]).stem
        text.text((x + 8, y + 3), f"{number}  {sticker['title']}", font=font, fill="#192635")
        _draw_row(sheet, x, y + 25, images[sticker["file"]])
    output = BytesIO()
    sheet.save(output, "PNG")
    return output.getvalue()


def owner_package(directory: Path, stickers: list[Sticker]) -> bytes:
    """Build a reproducible ZIP with all upload files and review evidence."""
    files = read_batch(directory)
    images = validate_batch(files)
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        payload = {name: (SOURCE / name).read_bytes() for name in OWNER_FILES}
        payload["contact-sheet.png"] = contact_sheet(stickers, images)
        payload.update({name: files[name] for name in images})
        for name, data in payload.items():
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
