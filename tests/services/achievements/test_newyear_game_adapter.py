from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from nani_pix_bot.jobs import newyear_achievement_posts
from nani_pix_bot.models.enums import EventType, GameStatus, SeasonStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import settings
from nani_pix_bot.services.achievements import newyear, newyear_actions, outbox
from nani_pix_bot.services.achievements.newyear import Action
from nani_pix_bot.services.achievements.newyear_games import Settlement, on_game_completed
from nani_pix_bot.services.events import to_event

_COMPLETED = datetime(2026, 12, 31, 21, tzinfo=UTC)


@dataclass(frozen=True)
class _Completion:
    ordinal: int
    completed_at: datetime = _COMPLETED


@dataclass(frozen=True)
class _Participant:
    player_id: int
    hosted: bool = False
    companion_key: str | None = None


def _event(session, game, event_type, actor, **data):
    row = EventLog(game_id=game.id, event_type=event_type, actor_id=actor, data=data)
    session.add(row)
    session.flush()
    return to_event(row)


def _game(session, status, *, host_is_bot=False):
    season = SeasonSchedule(
        run_id="newyear_1",
        start_at=datetime(2026, 12, 25, 21, tzinfo=UTC),
        end_at=datetime(2027, 1, 10, 21, tzinfo=UTC),
        status=SeasonStatus.CLOSING,
        created_by=1,
    )
    session.add_all(
        [season, *(Player(telegram_user_id=i, first_name=f"Player {i}") for i in range(1, 6))]
    )
    session.flush()
    game = Game(starter_id=1, season_id=season.id, status=status, hard_mode=host_is_bot)
    session.add(game)
    session.flush()
    return season, game


def test_terminal_game_digest_groups_players_and_correction(monkeypatch, session):
    monkeypatch.setattr(settings, "get_group_timezone", lambda _s: ZoneInfo("Europe/Moscow"))
    season, game = _game(session, GameStatus.UNSOLVED)
    participants = [_Participant(1, hosted=True), _Participant(2, companion_key="glitch")]
    participants.extend(_Participant(i) for i in (3, 4, 5))
    session.add_all(
        GameGuess(game_id=game.id, player_id=i, stage=1, text="guess") for i in range(2, 6)
    )
    _event(session, game, EventType.CLUE_SHARED, 3)
    event = _event(session, game, EventType.GAME_UNSOLVED, None)
    completed = Settlement(game, _Completion(25), event, participants, "dream_sequence")
    first = on_game_completed(session, completed)
    assert {g.player_id for g in first if g.key == "newyear_1.front_row"} == {1, 2, 3, 4, 5}
    assert {g.player_id for g in first if g.key == "newyear_1.full_house"} == {1}
    assert {g.player_id for g in first if g.key == "newyear_1.new_calendar"} == {1, 2, 3, 4, 5}
    assert {g.player_id for g in first if g.key == "newyear_1.pixel_twins"} == {2}
    assert not on_game_completed(session, completed)

    newyear.record_action(
        session,
        Action(season.id, "fortune", 1),
        {2: newyear_actions.fortune(date(2027, 1, 1), great_blessing=True)},
    )
    game.status, game.winner_id = GameStatus.WON, 2
    win = _event(session, game, EventType.GAME_WON, 2, stage=1, winner_wrong=0)
    corrected = Settlement(game, completed.completion, win, participants, "dream_sequence")
    later = {g.key for g in on_game_completed(session, corrected)}
    assert {
        "newyear_1.lucky_dream",
        "newyear_1.color_theory",
        "newyear_1.power_of_friendship",
        "newyear_1.no_spoilers",
        "newyear_1.opening_theme",
        "newyear_1.solo_act",
    } <= later
    assert newyear.progress_for(session, season.id, 2)["marathon_runner"] == 1
    assert not on_game_completed(session, completed)
    assert newyear.progress_for(session, season.id, 2)["opening_theme"] == 1
    rows = outbox.pending(session, 20)
    assert len(rows) == 2
    for lang in ("EN", "RU"):
        post = newyear_achievement_posts.render(session, rows[0], lang)
        assert post.row_ids == tuple(row.id for row in rows)
        assert post.dm_payload == "ach_newyear"
        assert "Player 2" in post.text
        assert ("Unlocks: 22" if lang == "EN" else "Открыто ступеней: 22") in post.text


def test_bot_round_keeps_natural_crossing_without_awarding_host(session):
    season, game = _game(session, GameStatus.UNSOLVED, host_is_bot=True)
    newyear.record_action(
        session,
        Action(season.id, "game", "previous", game_ordinal=79),
        {2: {"marathon_runner": ["79"]}},
    )
    event = _event(session, game, EventType.GAME_UNSOLVED, None)
    awards = on_game_completed(session, Settlement(game, _Completion(80), event, [], None))
    assert [(grant.player_id, grant.key) for grant in awards] == [(2, "newyear_1.all_nighter")]
    assert newyear.grants_for(session, season.id, 1) == []
