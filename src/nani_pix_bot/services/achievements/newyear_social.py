"""Achievement evidence from committed companion and friendship progress."""

from collections.abc import Mapping, Set
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import ItemSource, SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.achievements import newyear, newyear_actions
from nani_pix_bot.services.ny27_social.catalogue import BOND, FRIENDSHIP, PETS, RUN_ID, level
from nani_pix_bot.services.seasons import progress, schedule

_FRIEND_MILESTONES = dict(enumerate(newyear_actions.FriendshipLevel, start=3))


def record_friendship(
    session: Session,
    action: newyear.Action,
    player_id: int,
    scores: Mapping[str, int],
    preferred: Set[str],
) -> None:
    """Record the canonical relationship ranks and one game's accumulated bonuses."""
    ranks = {who: level(points, FRIENDSHIP) for who, points in scores.items()}
    milestones = {who: _FRIEND_MILESTONES[rank] for who, rank in ranks.items() if rank >= 3}
    facts = newyear_actions.friendship(milestones)
    facts.update(newyear_actions.preferred_friendships(preferred))
    newyear.record_action(session, action, {player_id: facts})


def owned_companions(session: Session, season_id: int, owner: int) -> set[str]:
    """List the canonical companions earned in this schedule."""
    prefix = f"{RUN_ID}/companion."
    items = session.scalars(
        select(OwnedItem.item_id).where(
            OwnedItem.player_id == owner,
            OwnedItem.season_id == season_id,
            OwnedItem.item_id.in_(tuple(f"{prefix}{pet}" for pet in PETS)),
        )
    )
    return {item.removeprefix(prefix) for item in items}


def record_bond(
    session: Session,
    season_id: int,
    game_id: int | None,
    player_id: int,
    bonds: Mapping[str, int],
) -> None:
    """Record each distinct combination of owned pets and attained bond levels."""
    owned = owned_companions(session, season_id, player_id)
    levels = {pet: level(bonds.get(pet, 0), BOND) for pet in PETS if pet in owned}
    if levels:
        signature = "".join(str(levels.get(pet, 0)) for pet in PETS)
        action = newyear.Action(season_id, "companion", f"{player_id}/bond/{signature}", game_id)
        newyear.record_action(session, action, {player_id: newyear_actions.bonds(levels)})


@dataclass(frozen=True)
class Accessory:
    """Season provenance for a successfully equipped pet accessory."""

    season_id: int
    item_id: str
    gift: bool
    active: bool


def accessory_origin(session: Session, player_id: int, item_id: str) -> Accessory | None:
    """Resolve the original gift schedule and lock it ahead of the equipment row."""
    owned = session.scalar(
        select(OwnedItem).where(OwnedItem.player_id == player_id, OwnedItem.item_id == item_id)
    )
    if owned is None:
        return None
    gift = owned.source == ItemSource.GIFT and owned.season_id is not None
    season = (
        session.get(SeasonSchedule, owned.season_id)
        if gift and owned.season_id is not None
        else schedule.active(session)
    )
    if season is None or season.run_id != RUN_ID:
        return None
    locked = progress.lock_season(session, season.id)
    if locked is None:
        return None
    return Accessory(locked.id, item_id, gift, locked.status == SeasonStatus.ACTIVE)


def record_equipment(session: Session, player_id: int, origin: Accessory) -> None:
    """Award gift equipment against its original schedule, including after close."""
    facts = newyear_actions.accessory_equipped(from_gift=origin.gift)
    if not origin.active:
        facts.pop("fashion_week")
    if origin.active or origin.gift:
        source = "gift_equip" if origin.gift else "companion"
        action = newyear.Action(origin.season_id, source, f"{player_id}/equip/{origin.item_id}")
        newyear.record_action(session, action, {player_id: facts})
