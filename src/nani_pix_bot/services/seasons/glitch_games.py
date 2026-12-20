"""Use the stored Sleepy Glitch throughout a New Year game."""

from random import Random
from typing import Protocol, cast

from loguru import logger
from sqlalchemy.orm import Session

from nani_pix_bot.models.game import Game
from nani_pix_bot.seasons.newyear_glitches import RUN_ID, GlitchKey
from nani_pix_bot.services import i18n
from nani_pix_bot.services.seasons import modifiers, sleepy_glitch

_RNG = Random()  # noqa: S311 - game variety


class _GlitchFields(Protocol):
    glitch_key: str | None
    glitch_seed: int | None


def on_activation(session: Session, game: Game, rng: sleepy_glitch.RollRng = _RNG) -> None:
    """Select and store the effect after tagging and event-day marking."""
    run = modifiers.season_of(session, game)
    if run is None or run.run_id != RUN_ID:
        return
    pick = sleepy_glitch.roll(rng, forced=game.event_day)
    fields: _GlitchFields = cast("_GlitchFields", game)
    fields.glitch_key = pick.key.value if pick else None
    fields.glitch_seed = pick.seed if pick else None
    logger.info(
        "sleepy glitch at activation: {glitch_key}",
        glitch_key=fields.glitch_key,
        event_day=game.event_day,
        game_id=game.id,
    )


def stored(game: Game) -> sleepy_glitch.Glitch | None:
    """Read the activation snapshot, including on reposts and corrections."""
    key = getattr(game, "glitch_key", None)
    seed = getattr(game, "glitch_seed", None)
    if key is None or seed is None:
        return None
    try:
        return sleepy_glitch.Glitch(GlitchKey(key), seed)
    except ValueError:
        logger.warning("unknown sleepy glitch {glitch_key!r}", glitch_key=key, game_id=game.id)
        return None


def is_clear(number: int, total: int) -> bool:
    """Glitches clear at stage five or on the final HARD MODE turn."""
    return number >= min(total, sleepy_glitch.CLEAN_STAGE)


def caption(glitch: GlitchKey, multiplier: int, lang: str, *, clear: bool = False) -> str:
    """Describe the stored glitch and total coin multiplier in the game topic."""
    key = "glitch.cleared" if clear else "glitch.active"
    return i18n.t(key, lang, name=i18n.t(f"glitch.name.{glitch}", lang), multiplier=multiplier)
