"""Packaged New Year artwork for the stage grade and glitch cue."""

from functools import cache
from pathlib import Path

from PIL import Image

from nani_pix_bot.seasons.newyear_glitches import RUN_ID, GlitchKey
from nani_pix_bot.services import sprites
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR

ART_DIR = SEASON_ART_DIR / RUN_ID


@cache
def _read(path: Path, fallback: str) -> Image.Image | None:
    try:
        with Image.open(path) as source:
            return source.convert("RGBA")
    except (OSError, Image.DecompressionBombError):
        sprites.log_missing(f"{RUN_ID}/{path.parent.name}/{path.name}", fallback)
        return None


def reaction(key: GlitchKey) -> Image.Image | None:
    """Return the illustration for the stored glitch."""
    return _read(ART_DIR / "glitches" / f"{key}.webp", "showing the caption and puzzle effect")


def grade_layers() -> tuple[Image.Image, Image.Image] | None:
    """Return both registered grade layers or use the procedural grade."""
    fallback = "drawing the procedural winter grade"
    lights = _read(ART_DIR / "grade" / "warm_edges.png", fallback)
    snow = _read(ART_DIR / "grade" / "snow.png", fallback)
    return (lights, snow) if lights is not None and snow is not None else None
