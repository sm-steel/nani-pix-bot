"""Static New Year frame art on the outer edge of the puzzle."""

from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path

from PIL import Image

from nani_pix_bot.seasons.newyear_visuals import FRAME_KEYS
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR

ART_DIR = SEASON_ART_DIR / "newyear_1" / "frames"
_EDGE_FRACTION = 0.12


@lru_cache(maxsize=2)
def _load(path: Path) -> Image.Image:
    with Image.open(path) as source:
        return source.convert("RGBA")


def art_path(key: str) -> Path | None:
    """Return the packaged overlay path when the key is a New Year frame."""
    return ART_DIR / f"{key}.png" if key in FRAME_KEYS else None


def require_art(key: str) -> None:
    """Raise for missing or unreadable New Year art before caching a preview."""
    if path := art_path(key):
        _load(path)


def _draw(key: str, image: Image.Image) -> Image.Image:
    overlay = _load(ART_DIR / f"{key}.png").resize(image.size, Image.Resampling.LANCZOS)
    w, h = image.size
    x, y = round(w * _EDGE_FRACTION), round(h * _EDGE_FRACTION)
    overlay.paste((0, 0, 0, 0), (x, y, w - x, h - y))
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


FRAMES: dict[str, Callable[[Image.Image], Image.Image]] = {
    key: partial(_draw, key) for key in FRAME_KEYS
}
