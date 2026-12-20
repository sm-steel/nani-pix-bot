from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from nani_pix_bot.models import event_log
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import (
    EventType,
    GameStatus,
    OutboxKind,
    PixelStage,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonBalance, SeasonSchedule, SeasonXp
from nani_pix_bot.models.season_progress import PlayerProgress, SeasonSnapshot
from nani_pix_bot.seasons.newyear_glitches import GlitchKey
from nani_pix_bot.seasons.newyear_story import REWARD_ITEMS
from nani_pix_bot.seasons.runs.newyear_1 import RUN
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.game import state
from nani_pix_bot.services.seasons import (
    dispatch,
    glitch_games,
    lifecycle,
    objectives,
    sleepy_glitch,
    story_room,
    story_store,
)
from nani_pix_bot.services.seasons.story_content import RUN_ID

START = datetime(2026, 12, 25, 21, tzinfo=UTC)
JAN_1 = datetime(2026, 12, 31, 21, tzinfo=UTC)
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
def story_dispatch(fake_runs, monkeypatch):
    fake_runs[RUN_ID] = RUN
    monkeypatch.setattr(dispatch, "_handlers", {})
    story_store.register()


@pytest.fixture
def set_clock(monkeypatch):
    game_clock, receipt_clock = Mock(), Mock()
    monkeypatch.setattr(state, "datetime", game_clock)
    monkeypatch.setattr(event_log, "datetime", receipt_clock)

    def set_time(at, receipt_at=None):
        game_clock.now.return_value = at
        receipt_clock.now.return_value = receipt_at or at

    return set_time


def _activate(session):
    game = Game(starter_id=1, title_english="Anime", status=GameStatus.SETUP)
    session.add(game)
    state.activate_game(session, game)
    return game


def _game(session, season, when, host=1, guesser=None):
    game = Game(
        season_id=season.id,
        starter_id=host or 1,
        hard_mode=host is None,
        title_english="Anime",
        status=GameStatus.UNSOLVED,
        current_stage=PixelStage.STAGE_5,
        ended_at=when,
    )
    session.add(game)
    session.flush()
    if guesser is not None:
        session.add(GameGuess(game_id=game.id, player_id=guesser, text="guess", stage=1))
    logged = LoggedEvent(game.id, EventType.GAME_UNSOLVED, None, None, game.id, {}, when)
    assert dispatch.on_event(session, logged) is dispatch.DispatchResult.TRANSACTIONAL
    return logged


def test_catch_up_then_natural_crossing_and_late_final_game(session, season, story_dispatch):
    season.status, season.started_at = SeasonStatus.SCHEDULED, None
    lifecycle.advance(session, START)
    _game(session, season, START)
    for _ in range(2, 10):
        _game(session, season, START, host=None)
    lifecycle.advance(session, JAN_9)
    assert story_store.read_progress(session, season.id).games == 9
    before_milestone = session.get_one(SeasonBalance, (season.id, 1))
    assert before_milestone.coins == 25
    assert objectives.done_keys(session, season.id, 1) == {"animation_collector"}
    assert not inventory.owns(session, 1, f"{RUN_ID}/trophy.marathon_medal")
    assert len(story_store.owned_cards(session, season.id, 1)) == 19
    posts = session.scalars(
        select(AnnouncementOutbox)
        .where(AnnouncementOutbox.kind == OutboxKind.MARATHON_STORY)
        .order_by(AnnouncementOutbox.id)
    )
    assert [row.payload["chapters"] for row in posts] == [[1], [2, 3, 4, 5, 6]]

    for _ in range(10, 80):
        _game(session, season, JAN_9, host=None)
    crossing = _game(session, season, JAN_9, host=None)
    assert dispatch.on_event(session, crossing) is dispatch.DispatchResult.DUPLICATE
    balance = session.get(SeasonBalance, (season.id, 1))
    assert balance is not None
    assert balance.coins == 105
    assert inventory.owns(session, 1, f"{RUN_ID}/trophy.marathon_medal")
    assert inventory.owns(session, 1, f"{RUN_ID}/title.all_nighter")

    season.status = SeasonStatus.CLOSING
    late = _game(session, season, END + timedelta(minutes=10), host=2)
    lifecycle.on_game_ended(session, late)
    assert season.status is SeasonStatus.ENDED
    assert story_store.archives(session) == (season,)
    assert story_store.read_progress(session, season.id).games == 81
    assert len(story_store.owned_cards(session, season.id, 2)) == 19
    assert not inventory.owns(session, 2, f"{RUN_ID}/trophy.marathon_medal")
    frozen = session.get_one(SeasonSnapshot, (season.id, "marathon_natural", "80"))
    assert frozen.data["contributors"] == [1]


def test_dispatch_awards_the_host_and_distinct_guesser_once(session, season, story_dispatch):
    first = _game(session, season, START, guesser=2)
    assert dispatch.on_event(session, first) is dispatch.DispatchResult.DUPLICATE
    for player in (1, 2):
        owned = story_store.owned_cards(session, season.id, player)
        assert len(owned) == 4
        assert {1, 2, 3} <= owned
        rows = objectives.status(session, season, RUN, player)
        album_goal = next(row for row in rows if row.objective.key == "animation_collector")
        assert album_goal.progress == 4
        assert not album_goal.done


def test_banked_bonus_chapters_with_no_contributors(session, season, story_dispatch):
    for _ in range(150):
        _game(session, season, START, host=None)
    assert story_store.read_progress(session, season.id).chapters == frozenset(range(1, 6))
    for milestone in ("80", "150"):
        frozen = session.get_one(SeasonSnapshot, (season.id, "marathon_natural", milestone))
        assert frozen.data["contributors"] == []
    assert session.scalar(select(SeasonBalance)) is None
    assert not inventory.owned(session, 1)
    lifecycle.advance(session, datetime(2026, 12, 31, 21, tzinfo=UTC))
    assert story_store.read_progress(session, season.id).chapters == frozenset(range(1, 10))


def test_real_run_grants_every_album_reward_in_eighteen_games(session, season, story_dispatch):
    day_before_catch_up = JAN_9 - timedelta(days=1)
    for _ in range(18):
        _game(session, season, day_before_catch_up)
    lifecycle.advance(session, JAN_9)
    assert story_store.owned_cards(session, season.id, 1) == set(range(1, 37))
    for name in ("popcorn", "clubroom", "end_credits", "collector", "film_strip", "first_sunrise"):
        assert inventory.owns(session, 1, f"{RUN_ID}/{REWARD_ITEMS[name].key}")
    assert objectives.done_keys(session, season.id, 1) == {"animation_collector"}


def test_run_catalogue_separates_story_cards_from_natural_rewards():
    content = RUN.content
    assert content is not None
    assert [milestone.games for milestone in content.milestones] == [
        0,
        10,
        25,
        40,
        60,
        80,
        100,
        125,
        150,
    ]
    assert content.rewards["marathon_chapter_6"] == (
        "album_card.31",
        "album_card.32",
        "album_card.33",
    )
    assert content.rewards["marathon_natural_80"] == ("title.all_nighter", "trophy.marathon_medal")
    assert content.rewards["marathon_natural_150"] == (
        "trophy.true_ending_crystal",
        "room_furniture.poster.framed_group_picture",
    )


def test_only_the_owner_can_display_an_earned_card(session, season, story_dispatch):
    _game(session, season, START)
    assert not story_room.display_card(session, season.id, 1, 2, 1)
    assert not story_room.display_card(session, season.id, 1, 1, 7)
    assert story_room.display_card(session, season.id, 1, 1, 1)
    room = session.get_one(PlayerProgress, (1, "room", "personal"))
    assert room.data["placements"]["poster_1"] == story_store.card_id(1)


def test_first_album_display_awards_move_in_once(session, season, story_dispatch):
    _game(session, season, START)
    assert "move_in" not in objectives.done_keys(session, season.id, 1)

    assert story_room.display_card(session, season.id, 1, 1, 1)
    assert "move_in" in objectives.done_keys(session, season.id, 1)
    assert story_room.display_card(session, season.id, 1, 1, 2)

    awarded = select(SeasonXp.amount).where(
        SeasonXp.season_id == season.id,
        SeasonXp.player_id == 1,
        SeasonXp.source == XpSource.OBJECTIVE,
        SeasonXp.game_id.is_(None),
    )
    assert session.scalars(awarded).all() == [20]


def test_clock_fires_at_the_group_local_gates_without_a_game(session, season):
    assert lifecycle.next_boundary(session, START) == datetime(2026, 12, 31, 21, tzinfo=UTC)
    assert lifecycle.next_boundary(session, datetime(2027, 1, 2, tzinfo=UTC)) == JAN_9
    assert lifecycle.next_boundary(session, JAN_9) == END


def test_midnight_game_queues_all_nighter_before_the_banked_finale(
    session, season, story_dispatch, set_clock, monkeypatch
):
    for _ in range(80):
        _game(session, season, START, host=None)
    assert 6 not in story_store.read_progress(session, season.id).chapters
    pick = sleepy_glitch.Glitch(GlitchKey.BROKEN_PROJECTOR, 717)
    roll = Mock(return_value=pick)
    monkeypatch.setattr(sleepy_glitch, "roll", roll)
    set_clock(JAN_1)

    game = _activate(session)
    assert game.event_day
    assert glitch_games.stored(game) == pick
    assert roll.call_args.kwargs == {"forced": True}
    state.force_unsolved(game, cause="timeout")
    lifecycle.advance(session, JAN_1)

    greeting = session.scalars(
        select(AnnouncementOutbox).where(AnnouncementOutbox.kind == OutboxKind.EVENT_DAY_START)
    ).one()
    chapters = session.scalars(
        select(AnnouncementOutbox).where(AnnouncementOutbox.kind == OutboxKind.MARATHON_STORY)
    )
    finale = next(post for post in chapters if post.payload["chapters"] == [6])
    assert greeting.id < finale.id


@pytest.mark.parametrize(("offset", "personal"), [(-1, 1), (0, 2)])
def test_album_draw_uses_completion_day_even_when_the_receipt_crosses_midnight(
    session, season, story_dispatch, set_clock, offset, personal
):
    set_clock(JAN_9 - timedelta(minutes=5))
    game = _activate(session)
    assert not game.event_day

    set_clock(JAN_9 + timedelta(seconds=offset), receipt_at=JAN_9)
    state.force_unsolved(game, cause="timeout")

    assert story_store.read_progress(session, season.id).chapters == frozenset(range(1, 7))
    assert len(story_store.owned_cards(session, season.id, 1)) == 18 + personal


def test_pending_closing_game_keeps_the_story_gate_on_the_clock(session, season, story_dispatch):
    season.end_at = JAN_1 - timedelta(minutes=28)
    session.add(Game(season_id=season.id, starter_id=1, status=GameStatus.ACTIVE))
    lifecycle.advance(session, season.end_at)

    assert season.status == SeasonStatus.CLOSING
    assert lifecycle.next_boundary(session, season.end_at) == JAN_1
