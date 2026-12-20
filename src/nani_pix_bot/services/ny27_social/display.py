"""Translate equipped companions into presentation-only render requests."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from nani_pix_bot.models.game import Game
from nani_pix_bot.services.game.win_facts import stage_number
from nani_pix_bot.services.ny27_social import companions
from nani_pix_bot.services.ny27_social.art import CompanionArt, Pose


def active(session: Session, player_id: int, pose: Pose = Pose.SLEEPING) -> CompanionArt | None:
    """Resolve the current visible pet, sleeping by default for rooms."""
    return from_equipment(companions.equipment(session, player_id), pose)


def from_equipment(selected: Mapping[str, Any], pose: Pose = Pose.SLEEPING) -> CompanionArt | None:
    """Resolve visible art from a stored wardrobe selection."""
    key = companions.key_for(selected.get("item_id"))
    if key is None or selected.get("hidden"):
        return None
    return CompanionArt(key, pose, selected.get("accessory"), selected.get("special", False))


def host(session: Session, game: Game, pose: Pose) -> CompanionArt | None:
    """Resolve the host's activation pet with the host's current display preference."""
    if game.bot_hosted:
        return None
    key = companions.key_for((game.season_companions or {}).get(str(game.starter_id)))
    if key is None:
        return None
    visible = active(session, game.starter_id, pose)
    if visible is not None:
        return visible if visible.key == key else CompanionArt(key, pose)
    return None


def ending(session: Session, game: Game, winner_id: int | None) -> CompanionArt | None:
    """Show the winner's pet, or the host's disappointed pet when nobody won."""
    if winner_id is None:
        return host(session, game, Pose.SAD)
    stage = stage_number(game)
    return active(session, winner_id, Pose.EXCITED if 1 <= stage <= 2 else Pose.CELEBRATING)


def for_stage(session: Session, game: Game) -> CompanionArt | None:
    """Choose the host's idle or wrong-guess pose for the current stage media."""
    pose = Pose.CONFUSED if game.total_guess_count else Pose.IDLE
    return host(session, game, pose)
