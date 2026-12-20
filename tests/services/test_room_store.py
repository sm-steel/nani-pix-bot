from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import JSON, Column, Integer, MetaData, String, Table, insert, select

from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.rooms import season, store
from nani_pix_bot.services.rooms.catalogue import Slot
from nani_pix_bot.services.rooms.clubroom import TRUE_ENDING_PHOTO
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT, STARTER_ITEMS, EditError

NOW = datetime(2027, 1, 10, 4, tzinfo=UTC)
CARD = "old/album_card.01"


@dataclass
class Row:
    data: dict


class Progress:
    def __init__(self, snapshots):
        self.rows = {}
        self.tables = snapshots
        self.locks = []

    def get_progress(self, session, player_id, kind, key):
        return self.rows.get((player_id, kind, key))

    def lock_progress(self, session, player_id, kind, key):
        self.locks.append((player_id, kind, key))
        return self.get_progress(session, player_id, kind, key)

    def lock_season(self, session, season_id):
        return session.get(SeasonSchedule, season_id)

    def save_progress(self, session, player_id, kind, key, data):
        row = Row(data)
        self.rows[player_id, kind, key] = row
        return row

    def snapshot(self, session, season_id, kind, key, data):
        current = select(self.tables.c.season_id).where(
            self.tables.c.season_id == season_id,
            self.tables.c.kind == kind,
            self.tables.c.key == key,
        )
        if session.scalar(current) is not None:
            return False
        session.execute(
            insert(self.tables).values(
                season_id=season_id,
                kind=kind,
                key=key,
                data=data,
            )
        )
        return True


@pytest.fixture
def core(session_factory, monkeypatch):
    with session_factory() as session:
        metadata = MetaData()
        completed = Table(
            "fixture_finished",
            metadata,
            Column("season_id", Integer),
            Column("game_id", Integer),
            Column("ordinal", Integer),
        )
        credited = Table(
            "fixture_players",
            metadata,
            Column("season_id", Integer),
            Column("game_id", Integer),
            Column("player_id", Integer),
        )
        snapshots = Table(
            "fixture_snapshots",
            metadata,
            Column("season_id", Integer),
            Column("kind", String),
            Column("key", String),
            Column("data", JSON),
        )
        metadata.create_all(session.connection())
        schedule = SeasonSchedule(
            run_id=store.RUN_ID,
            start_at=NOW,
            started_at=NOW,
            end_at=NOW,
            status=SeasonStatus.ACTIVE,
            created_by=10,
        )
        session.add(schedule)
        session.flush()
        progress = Progress(snapshots)
        probes = []

        def grant(_, owner, item):
            probes.append((owner, item))
            return True

        monkeypatch.setattr(store, "grant_room_item", grant)
        monkeypatch.setattr(
            season, "grant_room_item", lambda _, owner, item, __: probes.append((owner, item))
        )
        monkeypatch.setattr(
            store,
            "_owned",
            lambda *_: {
                CARD: store.DisplayItem(Slot.POSTER_1, "Card", "seasons/old/cards/01.webp")
            },
        )
        rooms = store.RoomStore(progress)
        club = season.ClubroomStore(rooms, season.ClubroomTables(completed, credited, snapshots))
        yield session, schedule, club, progress, probes


def test_starter_backfill_and_room_revision(core):
    session, schedule, club, progress, probes = core
    before = club.rooms.view(session, 5, "en")
    assert before.room.layout == DEFAULT_LAYOUT
    assert not progress.rows
    before = club.rooms.view(session, 5, "ru", initialize=True)
    assert set(probes) == {(5, key) for key in STARTER_ITEMS}
    club.rooms.view(session, 5, "en", initialize=True)
    assert len(probes) == len(STARTER_ITEMS)
    assert not club.rooms.save(session, 5, before.room, before.room.layout)
    assert (5, "objectives", f"{schedule.id}/room_saves") not in progress.rows
    draft = {**before.room.layout, Slot.POSTER_1: CARD}
    assert club.rooms.save(session, 5, before.room, draft)
    assert (5, "objectives", f"{schedule.id}/room_saves") in progress.rows
    with pytest.raises(EditError, match="stale"):
        club.rooms.save(session, 5, before.room, DEFAULT_LAYOUT)
    after = club.rooms.view(session, 5, "en").room
    assert after.revision == 1
    assert after.layout == draft
    assert set(progress.locks) == {(5, store.ROOM_KIND, store.LAYOUT_KEY)}


def test_late_tagged_game_and_frozen_companion_equipment(core):
    session, schedule, club, progress, probes = core
    for pid in (8, 3):
        progress.save_progress(
            session,
            pid,
            "equipment",
            "companion",
            {
                "item_id": "newyear_1/companion.mochi",
                "accessory": "bell",
            },
        )
    tables = club.tables
    session.execute(
        insert(tables.completions),
        [
            {"season_id": schedule.id, "game_id": 149, "ordinal": 149},
            {"season_id": schedule.id, "game_id": 150, "ordinal": 150},
        ],
    )
    session.execute(
        insert(tables.participants),
        [
            {"season_id": schedule.id, "game_id": 149, "player_id": 8},
            {"season_id": schedule.id, "game_id": 150, "player_id": 3},
        ],
    )
    schedule.status = SeasonStatus.CLOSING
    club.on_event(
        session,
        SimpleNamespace(
            season=schedule,
            completion=SimpleNamespace(ordinal=150),
            first_completion=True,
            new_participants=(3,),
        ),
    )
    assert probes == [(3, TRUE_ENDING_PHOTO), (8, TRUE_ENDING_PHOTO)]
    scene = club.view(session, NOW)
    assert scene.stage == 150
    assert [pet.player_id for pet in scene.pets] == [3, 8]
    assert scene.pets[0].accessory_key == "companions/mochi/accessories/bell.png"
    club.finalize(session, schedule, NOW)
    schedule.status = SeasonStatus.ENDED
    progress.save_progress(session, 3, "equipment", "companion", {})
    club.finalize(session, schedule, NOW)
    assert club.view(session, NOW) == scene.freeze()
