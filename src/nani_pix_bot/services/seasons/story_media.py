"""Load story illustrations and compose the private album grid."""

from collections.abc import Collection
from io import BytesIO
from pathlib import Path

from loguru import logger
from PIL import Image, ImageDraw, ImageOps

from nani_pix_bot.services.seasons.ending_album import CardSet

_TILE = (256, 144)
_GAP = 10


def _load(assets: Path, key: str) -> Image.Image | None:
    try:
        with Image.open(assets / key) as source:
            return source.convert("RGB")
    except OSError:
        logger.debug("story media unavailable for {asset}", asset=key)
        return None


def _jpeg(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def photo(assets: Path, key: str) -> bytes | None:
    """Load a runtime illustration for Telegram, with text fallback on missing media."""
    image = _load(assets, key)
    return _jpeg(image) if image is not None else None


def _placeholder(draw: ImageDraw.ImageDraw, x: int, y: int, number: int, earned: bool) -> None:
    width, height = _TILE
    ink = "#bea884" if earned else "#8a869d"
    draw.rounded_rectangle((x, y, x + width - 1, y + height - 1), radius=7, fill="#2f2c42")
    center = x + width // 2
    draw.ellipse((center - 13, y + 34, center + 13, y + 60), fill=ink)
    draw.rounded_rectangle((center - 26, y + 64, center + 26, y + 95), radius=12, fill=ink)
    draw.text((center, y + 112), f"{number:02}", fill="#f3e5d0", anchor="mm")


def thumbnails(assets: Path, group: CardSet, owned: Collection[int]) -> bytes:
    """Compose the six ordered slots, opening files only for owned cards."""
    width, height = _TILE
    grid = Image.new("RGB", (3 * width + 4 * _GAP, 2 * height + 3 * _GAP), "#1c192b")
    draw = ImageDraw.Draw(grid)
    for index, card in enumerate(group.cards):
        row, column = divmod(index, 3)
        x, y = _GAP + column * (width + _GAP), _GAP + row * (height + _GAP)
        earned = card.number in owned
        image = _load(assets, card.asset) if earned else None
        if image is None:
            _placeholder(draw, x, y, card.number, earned)
        else:
            grid.paste(ImageOps.fit(image, _TILE), (x, y))
    return _jpeg(grid)
