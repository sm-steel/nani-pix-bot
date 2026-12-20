"""Stage-image rendering with the season's visual style, the starter's
equipped host frame (seasons spec §3 `host_frame`, §5 style) and Nani Pix
(issue #461). Every stage-post site renders through here so all three are
applied uniformly: pixelate, then the season style and Sleepy Glitch, then
the frame and Nani Pix. The DM preview album and shop clue images use
their own rendering paths."""

from typing import NamedTuple

from loguru import logger
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import CosmeticSlot, PixelAlgorithm
from nani_pix_bot.models.game import Game
from nani_pix_bot.seasons.mechanics import HauntTwist
from nani_pix_bot.seasons.newyear_glitches import WINTER_STYLE
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import mascot
from nani_pix_bot.services import pixelate as pixelate_service
from nani_pix_bot.services.cosmetics import costume, frames, inventory
from nani_pix_bot.services.game import HardModeTurnProgress, StageProgress
from nani_pix_bot.services.mascot import Pose
from nani_pix_bot.services.ny27_social import art as companion_art
from nani_pix_bot.services.ny27_social import display as companion_display
from nani_pix_bot.services.seasons import (
    glitch_art,
    glitch_games,
    haunting,
    modifiers,
    multipliers,
    sleepy_glitch,
    styles,
    winter_grade,
)


class Haunt(NamedTuple):
    """The haunted twists a stage render wears, in the order they go on (a boss
    stacks several). Twists that faded on the last stage are already left out,
    so an empty tuple is a haunted game's clean last stage."""

    twists: tuple[HauntTwist, ...]


class SeasonLook(NamedTuple):
    """Season effects for a stage image, with haunts below the style and glitches above."""

    style: str | None = None
    haunt: Haunt | None = None
    glitch: sleepy_glitch.Glitch | None = None
    glitch_stage: int = 1


def frame_for(session: Session, game: Game) -> str | None:
    """The game starter's equipped frame look (None for a bot-started game,
    since the bot owns nothing)."""
    return inventory.look(session, game.starter_id, CosmeticSlot.HOST_FRAME)


def stage_png_with(
    image_bytes: bytes,
    width: int,
    algorithm: PixelAlgorithm,
    frame: str | None,
    look: SeasonLook | None = None,
) -> bytes:
    """Pixelate, then the haunted twist, style, glitch and frame
    on top. For renders outside a session (the keys are read inside it and
    passed in). Callers add Nani on top of the result (`mascot.add_to_png`)."""
    png = pixelate_service.pixelate(image_bytes, width, algorithm)
    if look is not None and look.haunt is not None:
        png = haunting.apply_twists(png, look.haunt.twists)
    if look is not None:
        png = _apply_style(png, look)
    if look is not None and look.glitch is not None:
        png = sleepy_glitch.apply(png, look.glitch, look.glitch_stage)
    if frame is None:
        return png
    logger.debug("framing the stage image with {frame!r}", frame=frame)
    return frames.apply_frame(png, frame)


def _apply_style(png: bytes, look: SeasonLook) -> bytes:
    if look.style is None:
        return png
    logger.debug("styling the stage image with {style!r}", style=look.style)
    if look.style == WINTER_STYLE and look.glitch and look.glitch_stage < sleepy_glitch.CLEAN_STAGE:
        return winter_grade.apply_art(png)
    return styles.apply_style(png, look.style)


def _progress(session: Session, game: Game) -> StageProgress | HardModeTurnProgress:
    return (
        game_service.hard_mode_turn_progress(game)
        if game.hard_mode
        else game_service.stage_progress(session, game)
    )


def stage_pose(session: Session, game: Game, *, overthrow: bool = False) -> Pose:
    """Nani's pose for `game`'s current stage (or HARD MODE turn); `overthrow`
    for turn 1 of a game the bot took by overthrow."""
    progress = _progress(session, game)
    return mascot.stage_pose(progress.number, progress.total, overthrow=overthrow)


def season_style(session: Session, game: Game) -> str | None:
    """The game's season style key, logged at INFO when there is one. Every
    stage render reads it through here (stage_png, /status) so the decision
    is in the log exactly once per render."""
    style = styles.style_for(session, game)
    if style is not None:
        logger.info("stage image in the season style {style!r}", style=style, game_id=game.id)
    return style


def stage_twists(session: Session, game: Game, number: int) -> tuple[HauntTwist, ...]:
    """The haunted twists stage `number` wears, logged at INFO when there are
    any, like `season_style`."""
    twists = haunting.twists_for_stage(modifiers.season_of(session, game), game, number)
    if twists:
        logger.info(
            "stage image haunted with {twists}",
            twists=", ".join(t.value for t in twists),
            stage=number,
            game_id=game.id,
        )
    return twists


def haunt_at(
    session: Session, game: Game, progress: StageProgress | HardModeTurnProgress
) -> Haunt | None:
    """The twists the game's stage (or HARD MODE turn) `progress` wears, with
    the ones that fade on the last stage left out, logged like `stage_twists`.
    Every site that renders or describes the current stage's twists reads it
    through here. None for a game that is not haunted."""
    twists = stage_twists(session, game, progress.number)
    if not twists:
        return None
    last = progress.number == progress.total
    faded = [t for t in twists if last and haunting.fades(game, t)]
    for twist in faded:
        logger.debug("{twist} faded on the last stage", twist=twist.value, game_id=game.id)
    return Haunt(tuple(t for t in twists if t not in faded))


def current_haunt(session: Session, game: Game) -> Haunt | None:
    """`haunt_at` for the game's current stage or turn."""
    return haunt_at(session, game, _progress(session, game))


def season_look(
    session: Session, game: Game, progress: StageProgress | HardModeTurnProgress
) -> SeasonLook:
    """Collect all effects for the current stage, including status reposts."""
    clear = glitch_games.is_clear(progress.number, progress.total)
    return SeasonLook(
        season_style(session, game),
        haunt_at(session, game, progress),
        glitch_games.stored(game),
        sleepy_glitch.CLEAN_STAGE if clear else progress.number,
    )


def caption_suffix(session: Session, game: Game, lang: str, number: int, total: int) -> str:
    """Append the season's stage announcement when an effect begins or clears."""
    pick = glitch_games.stored(game)
    if pick is None:
        return haunting.caption_suffix(session, game, lang, number, total)
    clear = glitch_games.is_clear(number, total)
    if number != 1 and not clear:
        return ""
    run = modifiers.season_of(session, game)
    if run is None:
        return ""
    return "\n" + glitch_games.caption(
        pick.key, multipliers.coin_multiplier(run, game), lang, clear=clear
    )


def costume_for(session: Session, game: Game) -> str | None:
    """The costume Nani wears on the game's stage images, logged at INFO when
    there is one, like `season_style`."""
    key = costume.for_game(session, game)
    if key is not None:
        logger.info(
            "Nani on the stage image in the {costume!r} costume", costume=key, game_id=game.id
        )
    return key


def decorate_stage(
    png: bytes,
    look: SeasonLook,
    pose: Pose,
    costume: str | None,
    companion: companion_art.CompanionArt | None,
) -> bytes:
    """Finish the current stage with Nani and the optional footer art."""
    dressed = mascot.add_to_png(png, pose, costume)
    reaction = (
        glitch_art.reaction(look.glitch.key) if look.glitch and look.glitch_stage == 1 else None
    )
    return companion_art.puzzle_still(dressed, companion, reaction=reaction)


def stage_png(
    session: Session,
    game: Game,
    image_bytes: bytes,
    width: int,
    overthrow: bool = False,
) -> bytes:
    """The stage image as posted: twisted, styled, framed, Nani on top in her
    pose and costume."""
    progress = _progress(session, game)
    look = season_look(session, game, progress)
    png = stage_png_with(
        image_bytes,
        width,
        game.pixel_algorithm,
        frame_for(session, game),
        look,
    )
    pose = mascot.stage_pose(progress.number, progress.total, overthrow=overthrow)
    return decorate_stage(
        png, look, pose, costume_for(session, game), companion_display.for_stage(session, game)
    )
