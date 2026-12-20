"""Bind room services to core when the New Year run and its tables are present."""

from datetime import datetime
from functools import cache
from importlib import import_module
from importlib.util import find_spec
from typing import cast

from sqlalchemy.orm import Session

from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import definition, registry
from nani_pix_bot.services.rooms.season import ClubroomStore, ClubroomTables
from nani_pix_bot.services.rooms.store import RUN_ID, ProgressApi, RoomStore

_MODELS = "nani_pix_bot.models.season_progress"
_PROGRESS = "nani_pix_bot.services.seasons.progress"
_DISPATCH = "nani_pix_bot.services.seasons.dispatch"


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


@cache
def core_clubroom() -> ClubroomStore | None:
    """Find core's storage and register the room event consumer once."""
    if any(find_spec(module) is None for module in (_MODELS, _PROGRESS, _DISPATCH)):
        return None
    if registry.get(RUN_ID) is None:
        return None
    models = import_module(_MODELS)
    rooms = RoomStore(cast(ProgressApi, import_module(_PROGRESS)), _award_move_in)
    clubroom = ClubroomStore(
        rooms,
        ClubroomTables(
            models.SeasonGameCompletion.__table__,
            models.SeasonGameParticipant.__table__,
            models.SeasonSnapshot.__table__,
        ),
    )
    import_module(_DISPATCH).register(RUN_ID, clubroom.on_event)
    return clubroom


def finalize_clubroom(session: Session, season: SeasonSchedule, now: datetime) -> None:
    """Freeze New Year replay inputs in the enclosing finalization transaction."""
    if season.run_id == RUN_ID and (clubroom := core_clubroom()) is not None:
        clubroom.finalize(session, season, now)
