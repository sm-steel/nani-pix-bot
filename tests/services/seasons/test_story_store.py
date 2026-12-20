from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import EventType, GameStatus, PixelStage, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonBalance, SeasonSchedule
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.seasons import ending_album as album
from nani_pix_bot.services.seasons import story_room, story_store

START = datetime(2026, 12, 25, 21, tzinfo=UTC)
END = datetime(2027, 1, 10, 21, tzinfo=UTC)
JAN_9 = datetime(2027, 1, 8, 21, tzinfo=UTC)


@pytest.fixture
def season(session, set_group_tz):
    row = SeasonSchedule(
        run_id="newyear_1",
        start_at=START,
        end_at=END,
        started_at=START,
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add_all([row, Player(telegram_user_id=1), Player(telegram_user_id=2)])
    set_group_tz("Europe/Moscow")
    session.flush()
    return row


@pytest.fixture
def shared_models(session, fake_runs):
    models = pytest.importorskip("nani_pix_bot.models.season_progress")
    models.Base.metadata.create_all(session.get_bind())
    base = fake_runs["demo_1"]
    rewards = tuple(replace(base.items[0], key=key) for key in story_store._REWARD_ITEMS.values())
    items = album.ALBUM_ITEMS + rewards
    fake_runs["newyear_1"] = replace(base, run_id="newyear_1", items=items)
    return models


def _game(session, season, models, ordinal, when, players=()):
    game = Game(
        season_id=season.id,
        starter_id=1,
        title_english="Anime",
        status=GameStatus.UNSOLVED,
        current_stage=PixelStage.STAGE_5,
        ended_at=when,
    )
    session.add(game)
    session.flush()
    result = models.SeasonGameCompletion(
        season_id=season.id,
        game_id=game.id,
        ordinal=ordinal,
        completed_at=when,
    )
    session.add(result)
    session.flush()
    session.add_all(
        [
            models.SeasonGameParticipant(
                season_id=season.id,
                game_id=game.id,
                player_id=pid,
                hosted=pid == 1,
            )
            for pid in players
        ]
    )
    session.flush()
    logged = LoggedEvent(ordinal, EventType.GAME_UNSOLVED, None, None, game.id, {}, when)
    return SimpleNamespace(
        season=season,
        event=logged,
        completion=result,
        new_participants=players,
        first_completion=True,
    )


def test_catch_up_then_natural_crossing_and_late_final_game(session, season, shared_models):
    models = shared_models
    story_store.advance(session, season, START)
    event = _game(session, season, models, 1, START, (1,))
    story_store.on_event(session, event)
    for ordinal in range(2, 80):
        _game(session, season, models, ordinal, START)
    story_store.advance(session, season, JAN_9)
    assert story_store.read_progress(session, season.id).games == 79
    assert session.get(SeasonBalance, (season.id, 1)) is None
    assert len(story_store.owned_cards(session, season.id, 1)) == 19
    posts = list(session.scalars(select(AnnouncementOutbox).order_by(AnnouncementOutbox.id)))
    assert [row.payload["chapters"] for row in posts] == [[1], [2, 3, 4, 5, 6]]

    crossing = _game(session, season, models, 80, JAN_9)
    story_store.on_event(session, crossing)
    crossing.first_completion = False
    story_store.on_event(session, crossing)
    balance = session.get(SeasonBalance, (season.id, 1))
    assert balance is not None
    assert balance.coins == 80

    season.status = SeasonStatus.CLOSING
    late = _game(session, season, models, 81, END + timedelta(minutes=10), (2,))
    story_store.on_event(session, late)
    season.status = SeasonStatus.ENDED
    assert story_store.archives(session) == (season,)
    assert story_store.read_progress(session, season.id).games == 81
    assert len(story_store.owned_cards(session, season.id, 2)) == 19
    assert session.get(SeasonBalance, (season.id, 2)) is None
    frozen = session.get(models.SeasonSnapshot, (season.id, "marathon_natural", "80"))
    assert frozen.data["contributors"] == [1]


def test_only_the_owner_can_display_an_earned_card(session, season, shared_models):
    pytest.importorskip("nani_pix_bot.services.rooms.store")
    event = _game(session, season, shared_models, 1, START, (1,))
    story_store.on_event(session, event)
    assert not story_room.display_card(session, season.id, 1, 2, 1)
    assert not story_room.display_card(session, season.id, 1, 1, 7)
    assert story_room.display_card(session, season.id, 1, 1, 1)
    room = session.get(shared_models.PlayerProgress, (1, "room", "personal"))
    assert room.data["placements"]["poster_1"] == story_store.card_id(1)


def test_clock_fires_at_the_group_local_gates_without_a_game(session, season):
    assert story_store.next_boundary(session, season, START) == datetime(
        2026, 12, 31, 21, tzinfo=UTC
    )
    assert story_store.next_boundary(session, season, datetime(2027, 1, 2, tzinfo=UTC)) == JAN_9
    assert story_store.next_boundary(session, season, JAN_9) is None
