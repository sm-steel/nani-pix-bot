"""Achievement evidence from the room service's persisted layout contract."""

from typing import Any

from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import PlayerProgress
from nani_pix_bot.services.achievements import newyear, newyear_actions, newyear_events
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.seasons import progress, schedule

_LAYOUT = ("room", "personal")
_FURNITURE = frozenset(
    {
        "wallpaper",
        "floor",
        "table",
        "seating",
        "screen",
        "shelf",
        "light",
        "decor",
        "bed",
        "seasonal",
    }
)


def _revision(data: dict[str, Any]) -> int:
    value = data.get("revision")
    return value if isinstance(value, int) else 0


def earning_season(
    session: Session, player_id: int, namespace: tuple[str, str], data: dict[str, Any]
) -> SeasonSchedule | None:
    """Lock the season before a new layout revision takes the player lock."""
    if namespace != _LAYOUT or not _revision(data):
        return None
    before = progress.get_progress(session, player_id, *_LAYOUT)
    if before is not None and _revision(data) <= _revision(before.data):
        return None
    season = schedule.active(session)
    if season is None or season.run_id != RUN_ID:
        return None
    return progress.lock_season(session, season.id)


def _placements(data: dict[str, Any]) -> dict[str, str]:
    raw = data.get("placements")
    if not isinstance(raw, dict):
        return {}
    return {
        slot: item
        for slot, item in raw.items()
        if isinstance(slot, str) and isinstance(item, str) and item.startswith(f"{RUN_ID}/")
    }


def _visible_companion(session: Session, owner: int) -> bool:
    companion = progress.get_progress(session, owner, "equipment", "companion")
    return bool(companion and companion.data.get("item_id") and not companion.data.get("hidden"))


def on_saved(
    session: Session, season: SeasonSchedule, row: PlayerProgress, previous: dict[str, Any]
) -> None:
    """Record a saved layout revision, including both poster anchors."""
    revision = _revision(row.data)
    if season.status != SeasonStatus.ACTIVE or revision <= _revision(previous):
        return
    placements = _placements(row.data)
    starters = row.data.get("starter_items", ())
    furniture = {
        slot: item.rsplit(".", 1)[-1]
        for slot, item in placements.items()
        if slot in _FURNITURE and item not in starters
    }
    trophies = {placements[slot] for slot in ("trophy_1", "trophy_2") if slot in placements}
    portrait = placements.get("portrait", "")
    facts = newyear_actions.room_layout(
        furniture,
        trophies,
        changed=True,
        signed_portrait=portrait.endswith("_signed"),
        has_pet=_visible_companion(session, row.player_id),
    )
    posters = (placements.get("poster_1", ""), placements.get("poster_2", ""))
    facts["double_feature"] = int(len(newyear_events.album_sets(posters)) == 2)
    action = newyear.Action(season.id, "room", f"{row.player_id}/layout/{revision}")
    newyear.record_action(session, action, {row.player_id: facts})


def on_visit(session: Session, visitor_id: int, owner_id: int) -> None:
    """Record a published visit to another member's room."""
    if visitor_id == owner_id:
        return
    season = schedule.active(session)
    if season is None or season.run_id != RUN_ID:
        return
    locked = progress.lock_season(session, season.id)
    if locked is None or locked.status != SeasonStatus.ACTIVE:
        return
    if session.get(Player, visitor_id) is not None:
        action = newyear.Action(season.id, "room", f"{visitor_id}/visit/{owner_id}")
        facts = newyear_actions.room_visit(visitor_id, owner_id)
        newyear.record_action(session, action, {visitor_id: facts})
