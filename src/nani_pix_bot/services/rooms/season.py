"""Transactional New Year room rewards and archived clubroom views."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, cast

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import FromClause

from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import settings
from nani_pix_bot.services.events import as_utc
from nani_pix_bot.services.rooms.catalogue import participation_unlocks
from nani_pix_bot.services.rooms.clubroom import (
    ClubroomPayload,
    ClubroomProgress,
    ClubroomScene,
    clubroom_scene,
    true_ending_grants,
)
from nani_pix_bot.services.rooms.store import (
    RUN_ID,
    RoomStore,
    grant_room_item,
    newyear_schedule,
)

_KIND = "clubroom"
_SNAPSHOT = "final"


class _Completion(Protocol):
    @property
    def ordinal(self) -> int: ...


class RoomSeasonEvent(Protocol):
    """Fields of a core dispatch event used by room rewards."""

    @property
    def season(self) -> SeasonSchedule:
        """The tagged schedule."""
        ...

    @property
    def completion(self) -> _Completion | None:
        """The natural completion, if any."""
        ...

    @property
    def first_completion(self) -> bool:
        """Whether the natural completion is new."""
        ...

    @property
    def new_participants(self) -> tuple[int, ...]:
        """Human players newly credited for this game."""
        ...


@dataclass(frozen=True)
class ClubroomTables:
    """Read-only queries over core's completion, participation and snapshot tables."""

    completions: FromClause
    participants: FromClause
    snapshots: FromClause


class ClubroomStore:
    """Render inputs and rewards backed by core's tagged game history."""

    def __init__(self, rooms: RoomStore, tables: ClubroomTables) -> None:
        self.rooms = rooms
        self.tables = tables

    def _contributors(
        self, session: Session, season_id: int, maximum: int, *, lock: bool = False
    ) -> list[int]:
        credited = self.tables.participants.c
        completed = self.tables.completions.c
        stmt = (
            select(credited.player_id)
            .join(
                self.tables.completions,
                (credited.season_id == completed.season_id)
                & (credited.game_id == completed.game_id),
            )
            .where(credited.season_id == season_id, completed.ordinal <= maximum)
            .order_by(credited.player_id)
        )
        if lock:
            return sorted(set(session.scalars(stmt.with_for_update())))
        return list(session.scalars(stmt.distinct()))

    def _natural_progress(
        self, session: Session, season_id: int, *, lock: bool
    ) -> ClubroomProgress:
        completed = self.tables.completions.c
        latest = (
            select(completed.ordinal)
            .where(completed.season_id == season_id)
            .order_by(completed.ordinal.desc())
            .limit(1)
        )
        count = session.scalar(latest.with_for_update() if lock else latest) or 0
        pets = tuple(
            pet
            for owner in self._contributors(session, season_id, count, lock=lock)
            if (pet := self.rooms.participant_pet(session, owner)) is not None
        )
        return ClubroomProgress(count, pets)

    def _live(
        self, session: Session, season_id: int, now: datetime, *, lock: bool = False
    ) -> ClubroomScene:
        local_date = as_utc(now).astimezone(settings.get_group_timezone(session)).date()
        return clubroom_scene(self._natural_progress(session, season_id, lock=lock), local_date)

    def view(self, session: Session, now: datetime) -> ClubroomScene | None:
        """Return the live room, or replay the saved scene after closure."""
        season = newyear_schedule(session)
        if season is None:
            return None
        if season.status != SeasonStatus.ENDED:
            return self._live(session, season.id, now)
        columns = self.tables.snapshots.c
        payload = session.scalar(
            select(columns.data).where(
                columns.season_id == season.id, columns.kind == _KIND, columns.key == _SNAPSHOT
            )
        )
        return ClubroomScene.from_payload(cast(ClubroomPayload, payload)) if payload else None

    def finalize(self, session: Session, season: SeasonSchedule, now: datetime) -> None:
        """Freeze only after the season lifecycle has settled its last tagged game."""
        if season.run_id != RUN_ID:
            return
        scene = self._live(session, season.id, now, lock=True).freeze()
        if self.rooms.progress.snapshot(
            session, season.id, _KIND, _SNAPSHOT, dict(scene.to_payload())
        ):
            logger.info(
                "froze the clubroom at stage {stage}", stage=scene.stage, season_id=season.id
            )

    def on_event(self, session: Session, payload: RoomSeasonEvent) -> None:
        """Settle furniture and the True Ending photo within core dispatch."""
        for player_id in payload.new_participants:
            self._grant_furniture(session, payload.season.id, player_id)
        completion = payload.completion
        if completion is not None and payload.first_completion and completion.ordinal == 150:
            players = self._contributors(session, payload.season.id, completion.ordinal, lock=True)
            for player_id, item_id in true_ending_grants(149, completion.ordinal, players):
                grant_room_item(session, player_id, item_id, payload.season.id)

    def _grant_furniture(self, session: Session, season_id: int, player_id: int) -> None:
        credited = self.tables.participants.c
        games = select(credited.game_id).where(
            credited.season_id == season_id,
            credited.player_id == player_id,
        )
        count = len(list(session.scalars(games.with_for_update())))
        earned = participation_unlocks(count) - participation_unlocks(count - 1)
        for item_id in sorted(earned):
            grant_room_item(session, player_id, item_id, season_id)
