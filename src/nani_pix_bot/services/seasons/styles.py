"""Season visual styles (seasons spec §5): a post-processor over a season
game's pixelated stage image, under the host's frame. A run names its style
by key; the drawing code lives here, outside the frozen run modules."""

from collections.abc import Callable, Mapping
from types import MappingProxyType

from loguru import logger
from PIL import Image
from sqlalchemy.orm import Session

from nani_pix_bot.models.game import Game
from nani_pix_bot.seasons.definition import SeasonRun
from nani_pix_bot.seasons.newyear_glitches import RUN_ID, WINTER_STYLE
from nani_pix_bot.services import stage_image
from nani_pix_bot.services.seasons import modifiers, moonlit, watercolor, winter_grade


def _plain(image: Image.Image) -> Image.Image:
    return image.convert("RGB")


STYLES: Mapping[str, Callable[[Image.Image], Image.Image]] = MappingProxyType(
    {
        "plain": _plain,
        "watercolor": watercolor.watercolor,
        "moonlit": moonlit.moonlit,
        WINTER_STYLE: winter_grade.draw,
    }
)


def style_for(session: Session, game: Game) -> str | None:
    """The style key of the game's season run; None for an untagged game."""
    run = modifiers.season_of(session, game)
    if run is None:
        return None
    return run.style or (WINTER_STYLE if run.run_id == RUN_ID else None)


def apply_style(png: bytes, key: str) -> bytes:
    draw = STYLES.get(key)
    if draw is None:
        logger.warning("unknown season style {style!r} — posting the stage unstyled", style=key)
        return png
    return stage_image.redraw_or_keep(png, draw, "style", key)


def problems(run: SeasonRun) -> list[str]:
    """Everything wrong with `run`'s style key; [] when it is valid."""
    if run.style is not None and run.style not in STYLES:
        return [f"style {run.style!r}: no such style"]
    return []
