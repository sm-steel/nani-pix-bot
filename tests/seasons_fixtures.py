from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.enums import EventType, GameStatus, PixelStage, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import events, settings
from nani_pix_bot.services.game import state

STARTER, WINNER = 2, 1
NOW = datetime(2026, 11, 1, tzinfo=UTC)


@pytest.fixture
def freeze_game_clock(monkeypatch):
    """Keep game timestamps inside the test's historical season."""

    def freeze(at: datetime = NOW) -> None:
        monkeypatch.setattr(state, "datetime", Mock(now=Mock(return_value=at)))

    return freeze


@pytest.fixture
def fake_runs(monkeypatch):
    """Not autouse: this module is a suite-wide plugin, so each season-related
    test folder opts in with its own small autouse wrapper."""
    runs = registry.discover("tests.seasons.fake_runs")
    monkeypatch.setattr(registry, "all_runs", lambda: runs)
    registry.all_items.cache_clear()
    yield runs
    registry.all_items.cache_clear()


def _make_game(session, *, season_id, hard_mode=False) -> Game:
    session.add_all([Player(telegram_user_id=u) for u in (WINNER, STARTER)])
    game = Game(
        starter_id=STARTER,
        status=GameStatus.ACTIVE,
        current_stage=PixelStage.STAGE_1,
        title_english="Clannad",
        season_id=season_id,
        hard_mode=hard_mode,
    )
    session.add(game)
    session.flush()
    return game


@pytest.fixture
def active_season(session) -> SeasonSchedule:
    row = SeasonSchedule(
        run_id="demo_1",
        start_at=NOW - timedelta(days=1),
        end_at=NOW + timedelta(days=9),
        status=SeasonStatus.ACTIVE,
        created_by=9,
    )
    session.add(row)
    session.flush()
    return row


@pytest.fixture
def tagged_game(session, active_season) -> Game:
    """A game started by player 2 inside the active demo_1 season."""
    return _make_game(session, season_id=active_season.id)


@pytest.fixture
def bot_tagged_game(session, active_season) -> Game:
    return _make_game(session, season_id=active_season.id, hard_mode=True)


@pytest.fixture
def untagged_game(session) -> Game:
    return _make_game(session, season_id=None)


@pytest.fixture
def end_season(session, active_season):
    def _end() -> None:
        active_season.status = SeasonStatus.ENDED
        session.flush()

    return _end


def _game_in_use(request) -> Game:
    for name in ("tagged_game", "bot_tagged_game", "untagged_game", "haunted_game"):
        if name in request.fixturenames:
            return request.getfixturevalue(name)
    raise LookupError("emit_* needs a tagged_game, bot_tagged_game or untagged_game fixture")


@pytest.fixture
def emit_win(session, request):
    game = _game_in_use(request)

    def _emit(*, winner: int, stage: int) -> None:
        events.emit(
            session,
            EventType.GAME_WON,
            events.Involved(actor_id=winner, subject_id=STARTER, game_id=game.id),
            stage=stage,
            hard_mode=False,
        )

    return _emit


@pytest.fixture
def emit_unsolved(session, request):
    game = _game_in_use(request)

    def _emit() -> None:
        events.emit(
            session,
            EventType.GAME_UNSOLVED,
            events.Involved(subject_id=STARTER, game_id=game.id),
        )

    return _emit


@pytest.fixture
def emit_guess(session, request):
    game = _game_in_use(request)

    def _emit(*, player: int) -> None:
        session.add(GameGuess(game_id=game.id, player_id=player, text="x", stage=1, correct=False))
        session.flush()
        events.emit(
            session,
            EventType.GUESS,
            events.Involved(actor_id=player, game_id=game.id),
        )

    return _emit


@pytest.fixture
def buyer(session, request) -> Player:
    """Player 1, created by whichever game fixture the test uses."""
    _game_in_use(request)
    player = session.get(Player, WINNER)
    assert player is not None
    return player


class FixedRng:
    """A stand-in for random.Random with fixed answers (index into choice)."""

    def __init__(self, *, randrange: int = 0, choice: int = 0) -> None:
        self._randrange, self._choice = randrange, choice

    def randrange(self, _stop: int) -> int:
        return self._randrange

    def choice(self, seq):
        return seq[self._choice]


@pytest.fixture
def haunted_season(session) -> SeasonSchedule:
    """An active demo_3 season (haunt 25%, event day Oct 31) around Oct 31 2026."""
    row = SeasonSchedule(
        run_id="demo_3",
        start_at=datetime(2026, 10, 26, tzinfo=UTC),
        end_at=datetime(2026, 11, 9, tzinfo=UTC),
        status=SeasonStatus.ACTIVE,
        created_by=9,
    )
    session.add(row)
    session.flush()
    return row


@pytest.fixture
def yokai_season(haunted_season) -> SeasonSchedule:
    """The demo_3 season again, named for the group-goal tests (goal 10, bone set of 3)."""
    return haunted_season


@pytest.fixture
def finished_game(session, yokai_season):
    """Adds a game of the yokai season with its guesses and players."""

    def _add(status, *, guessers=(), **game_fields) -> Game:
        """game_fields are Game columns (haunt_twist, event_day, boss_game, hard_mode,
        winner_id, starter_id, season_id...), defaulting to a game of the yokai season."""
        fields = {"starter_id": STARTER, "season_id": yokai_season.id} | game_fields
        winner = fields.get("winner_id")
        for uid in {fields["starter_id"], *guessers, *([winner] if winner else [])}:
            if session.get(Player, uid) is None:
                session.add(Player(telegram_user_id=uid))
        session.flush()
        game = Game(
            status=status, current_stage=PixelStage.STAGE_1, title_english="Clannad", **fields
        )
        session.add(game)
        session.flush()
        session.add_all(
            GameGuess(game_id=game.id, player_id=u, text="x", stage=1, correct=u == winner)
            for u in guessers
        )
        session.flush()
        return game

    return _add


@pytest.fixture
def haunted_game(session, haunted_season) -> Game:
    return _make_game(session, season_id=haunted_season.id)


@pytest.fixture
def set_group_tz(session):
    def _set(name: str) -> None:
        session.add(BotSettings(id=settings.SETTINGS_ID, quiet_timezone=name))
        session.flush()

    return _set
