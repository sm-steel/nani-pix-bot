from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import CosmeticSlot, GameStatus, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import events
from nani_pix_bot.services.game import state
from nani_pix_bot.services.rooms import catalogue
from nani_pix_bot.services.rooms.catalogue import RUN_ID, TRUE_ENDING_PHOTO
from nani_pix_bot.services.rooms.integration import core_clubroom
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT, STARTER_ITEMS, EditError, change
from nani_pix_bot.services.rooms.store import LAYOUT_KEY, ROOM_KIND
from nani_pix_bot.services.seasons import dispatch, progress

NOW = datetime(2027, 1, 10, 4, tzinfo=UTC)
TATAMI = "newyear_1/room_furniture.floor.tatami"


@pytest.fixture
def integrated(session_factory, monkeypatch):
    base = registry.discover("tests.seasons.fake_runs")["demo_1"]
    # The fixture supplies the unreleased run catalogue, using a legacy enum
    # member until the economy branch registers room_furniture.
    items = catalogue.inventory_items(CosmeticSlot.PROFILE_BANNER)
    run = replace(base, run_id=RUN_ID, items=items)
    monkeypatch.setattr(registry, "get", lambda run_id: run if run_id == RUN_ID else None)
    by_id = {
        f"{RUN_ID}/{item.key}": registry.ResolvedItem(f"{RUN_ID}/{item.key}", run, item)
        for item in items
    }
    monkeypatch.setattr(registry, "item", by_id.get)
    monkeypatch.setattr(dispatch, "_handlers", {})
    to_event = events.to_event
    monkeypatch.setattr(events, "to_event", lambda row: replace(to_event(row), occurred_at=NOW))
    with session_factory() as session:
        session.add_all([Player(telegram_user_id=3), Player(telegram_user_id=8)])
        season = SeasonSchedule(
            run_id=RUN_ID,
            start_at=NOW - timedelta(days=14),
            started_at=NOW - timedelta(days=14),
            end_at=NOW - timedelta(hours=1),
            status=SeasonStatus.ACTIVE,
            created_by=3,
        )
        session.add(season)
        session.flush()
        yield session, season, core_clubroom()


def _holdings(session, player_id):
    return set(session.scalars(select(OwnedItem.item_id).where(OwnedItem.player_id == player_id)))


def test_real_progress_backfill_locked_save_and_carry_over(integrated):
    session, season, club = integrated
    assert club is not None
    rooms = club.rooms
    assert rooms.view(session, 3, "RU").room.layout == DEFAULT_LAYOUT
    assert not _holdings(session, 3)
    assert progress.get_progress(session, 3, ROOM_KIND, LAYOUT_KEY) is None
    first = rooms.view(session, 3, "RU", initialize=True)
    assert _holdings(session, 3) == STARTER_ITEMS
    assert first.items[DEFAULT_LAYOUT[catalogue.Slot.FLOOR]].name == "Деревянный пол"
    assert rooms.view(session, 3, "EN").items[DEFAULT_LAYOUT[catalogue.Slot.FLOOR]].name == (
        "Wood floor"
    )
    with pytest.raises(EditError, match="unowned"):
        change(first.room.layout, catalogue.Slot.FLOOR, TATAMI, first.bindings())

    floor = catalogue.Slot.FLOOR
    chosen = "newyear_1/room_furniture.floor.checker"
    for ordinal in range(1, 4):
        game = Game(starter_id=3, status=GameStatus.ACTIVE, season_id=season.id)
        session.add(game)
        session.flush()
        state.force_unsolved(game, cause="timeout")
        if ordinal < 3:
            assert chosen not in _holdings(session, 3)

    owned = rooms.view(session, 3, "EN")
    assert chosen in _holdings(session, 3)
    draft = change(owned.room.layout, floor, chosen, owned.bindings())
    assert rooms.save(session, 3, owned.room, draft)
    with pytest.raises(EditError, match="stale"):
        rooms.save(session, 3, owned.room, DEFAULT_LAYOUT)
    season.status = SeasonStatus.ENDED
    session.flush()
    revisited = rooms.view(session, 3, "EN")
    assert revisited.room.layout == draft
    assert rooms.save(session, 3, revisited.room, DEFAULT_LAYOUT)
    assert chosen in _holdings(session, 3)


def test_starter_backfill_retries_an_item_missing_from_catalogue(integrated, monkeypatch):
    session, _, club = integrated
    assert club is not None
    missing = DEFAULT_LAYOUT[catalogue.Slot.FLOOR]
    resolve = registry.item
    with monkeypatch.context() as temporary:
        temporary.setattr(registry, "item", lambda key: None if key == missing else resolve(key))
        club.rooms.view(session, 3, "EN", initialize=True)
        assert _holdings(session, 3) == STARTER_ITEMS - {missing}
    club.rooms.view(session, 3, "EN", initialize=True)
    assert _holdings(session, 3) == STARTER_ITEMS


def test_real_late_completion_triggers_photo_and_freezes_archive(integrated):
    session, season, club = integrated
    assert club is not None
    earlier = Game(starter_id=8, status=GameStatus.UNSOLVED, season_id=season.id)
    late = Game(starter_id=3, status=GameStatus.ACTIVE, season_id=season.id)
    session.add_all([earlier, late])
    session.flush()
    session.add(
        SeasonGameCompletion(
            season_id=season.id,
            game_id=earlier.id,
            ordinal=149,
            completed_at=NOW,
        )
    )
    session.flush()
    session.add(
        SeasonGameParticipant(
            season_id=season.id,
            game_id=earlier.id,
            player_id=8,
            hosted=True,
        )
    )
    for player in (3, 8):
        progress.save_progress(
            session,
            player,
            "equipment",
            "companion",
            {
                "item_id": "newyear_1/companion.mochi",
                "accessory": "bell",
            },
        )
    season.status = SeasonStatus.CLOSING
    session.flush()
    assert club.view(session, NOW).stage == 125
    state.force_unsolved(late, cause="timeout")
    assert season.status == SeasonStatus.ENDED
    assert all(TRUE_ENDING_PHOTO in _holdings(session, player) for player in (3, 8))
    archived = club.view(session, NOW)
    assert archived.stage == archived.completed == 150
    assert [pet.player_id for pet in archived.page(0)] == [3, 8]
    assert archived.page(0)[0].accessory_key == "companions/accessories/bell.png"
    assert archived.caption("RU") != archived.caption("EN")
    progress.save_progress(session, 3, "equipment", "companion", {"hidden": True})
    assert club.view(session, NOW + timedelta(days=1)) == archived
