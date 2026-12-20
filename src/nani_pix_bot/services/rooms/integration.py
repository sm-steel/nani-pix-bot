"""Register the New Year rooms on core's transactional event pipeline."""

from datetime import datetime
from importlib import import_module

from sqlalchemy.orm import Session

from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import (
    SeasonGameCompletion,
    SeasonGameParticipant,
    SeasonSnapshot,
)
from nani_pix_bot.seasons import definition, registry
from nani_pix_bot.services.rooms.catalogue import RUN_ID
from nani_pix_bot.services.rooms.season import ClubroomStore, ClubroomTables
from nani_pix_bot.services.rooms.store import RoomStore
from nani_pix_bot.services.seasons import dispatch, progress


def _award_move_in(session: Session, schedule: SeasonSchedule, player_id: int) -> None:
    objectives = import_module("nani_pix_bot.services.seasons.objectives")
    goal = getattr(definition, "SnapshotGoalKind", None)
    make_progress = getattr(objectives, "Progress", None)
    synchronize = getattr(objectives, "sync_progress", None)
    if goal is not None and make_progress is not None and synchronize is not None:
        synchronize(
            session,
            schedule,
            session.get_one(Player, player_id),
            make_progress({goal.ROOM_SAVES: 1}),
        )


_CLUBROOM = ClubroomStore(
    RoomStore(progress, _award_move_in),
    ClubroomTables(
        SeasonGameCompletion.__table__,
        SeasonGameParticipant.__table__,
        SeasonSnapshot.__table__,
    ),
)


def core_clubroom() -> ClubroomStore | None:
    """Register the room event consumer for the installed New Year run."""
    if registry.get(RUN_ID) is None:
        return None
    dispatch.register(RUN_ID, _CLUBROOM.on_event)
    return _CLUBROOM


def finalize_clubroom(session: Session, season: SeasonSchedule, now: datetime) -> None:
    """Freeze New Year replay inputs in the enclosing finalization transaction."""
    if season.run_id == RUN_ID:
        _CLUBROOM.finalize(session, season, now)
