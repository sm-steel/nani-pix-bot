"""Compare synthetic Moscow-day traces with the registered New Year run."""

from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot import app
from nani_pix_bot.models import cosmetics, event_log
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    Currency,
    CurrencyReason,
    EventType,
    GameStatus,
    OutboxKind,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule, SeasonXp
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.newyear_glitches import GlitchKey
from nani_pix_bot.services import achievements, events
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import guesses, refinish, state
from nani_pix_bot.services.ny27_cabinet import cabinet
from nani_pix_bot.services.ny27_social import companions
from nani_pix_bot.services.seasons import (
    conversion,
    dispatch,
    glitch_games,
    lifecycle,
    objectives,
    participation,
    schedule,
    season_pass,
    story_store,
)
from scripts.ny27_balance_actions import equip
from scripts.ny27_balance_game import Game as ReplayGame
from scripts.ny27_balance_replay import Replay
from scripts.ny27_balance_rules import (
    CATCH_UP,
    END,
    END_AT,
    GLITCHES,
    MOSCOW,
    NEW_YEAR,
    START,
    START_AT,
    SimulationRandom,
)
from scripts.ny27_balance_scenarios import SCENARIOS, generate_games
from tests.test_app import _config

SEED = 539
BOT_ID = 99


class _Clock(datetime):
    current: datetime

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


class _GlitchDraw:
    key: str | None = None
    event_day: bool = False

    def randrange(self, stop: int) -> int:
        if stop == 100:
            return 99 if self.event_day or self.key is None else 0
        assert stop == len(GlitchKey)
        assert self.key is not None
        return tuple(GlitchKey).index(GlitchKey(self.key))

    def getrandbits(self, bits: int) -> int:
        assert bits == 63
        return SEED


@pytest.fixture
def draw(monkeypatch: pytest.MonkeyPatch) -> _GlitchDraw:
    roll = _GlitchDraw()
    monkeypatch.setattr(glitch_games._RNG, "randrange", roll.randrange)
    monkeypatch.setattr(glitch_games._RNG, "getrandbits", roll.getrandbits)
    return roll


def _at(day: date, hour: int = 0) -> datetime:
    return datetime.combine(day, time(hour), MOSCOW)


@pytest.fixture
async def production_handlers(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setattr(dispatch, "_handlers", {})
    application = app.build_application(_config())
    try:
        yield
    finally:
        await app._post_shutdown(application)


@pytest.fixture
def newyear(
    session: Session, monkeypatch: pytest.MonkeyPatch, production_handlers
) -> SeasonSchedule:
    run = registry.get("newyear_1")
    assert run is not None
    monkeypatch.setattr(state, "datetime", _Clock)
    monkeypatch.setattr(event_log, "datetime", _Clock)
    monkeypatch.setattr(cosmetics, "datetime", _Clock)
    _Clock.current = START_AT
    session.add(BotSettings(quiet_timezone=MOSCOW.key))
    session.add_all(Player(telegram_user_id=pid) for pid in (*range(1, 13), BOT_ID))
    request = schedule.ScheduleRequest(
        run.run_id, START_AT.astimezone(UTC), END_AT.astimezone(UTC), BOT_ID
    )
    before_start = request.start_at - timedelta(seconds=1)
    season = schedule.schedule(session, request, before_start)
    assert lifecycle.advance(session, before_start) == []
    assert season.status == SeasonStatus.SCHEDULED
    assert schedule.active(session) is None
    assert lifecycle.next_boundary(session, before_start) == request.start_at
    lifecycle.advance(session, _Clock.current)
    assert season.status == SeasonStatus.ACTIVE
    assert schedule.active(session) == season
    return season


def test_scheduled_new_year_crosses_the_moscow_boundaries(session, newyear) -> None:
    event_start = _at(NEW_YEAR)
    event_end = _at(NEW_YEAR + timedelta(days=1))
    catch_up = _at(CATCH_UP)
    season_end = END_AT
    before_new_year = event_start - timedelta(seconds=1)
    assert lifecycle.next_boundary(session, before_new_year) == event_start
    lifecycle.advance(session, before_new_year)
    lifecycle.advance(session, event_start)
    assert lifecycle.next_boundary(session, event_start) == event_end
    lifecycle.advance(session, event_end)
    assert lifecycle.next_boundary(session, event_end) == catch_up
    lifecycle.advance(session, catch_up)
    assert lifecycle.next_boundary(session, catch_up) == season_end
    lifecycle.advance(session, season_end)

    assert newyear.status == SeasonStatus.ENDED
    expected = [
        OutboxKind.SEASON_TEASER,
        OutboxKind.SEASON_START,
        OutboxKind.EVENT_DAY_START,
        OutboxKind.EVENT_DAY_END,
        OutboxKind.SEASON_END,
    ]
    stmt = (
        select(AnnouncementOutbox.kind)
        .where(AnnouncementOutbox.kind.in_(expected))
        .order_by(AnnouncementOutbox.id)
    )
    assert list(session.scalars(stmt)) == expected


def _start(
    session: Session,
    spec: ReplayGame,
    draw: _GlitchDraw,
    *,
    at: datetime | None = None,
) -> Game:
    _Clock.current = at if at is not None else _at(spec.activated, 12)
    draw.key = spec.glitch
    draw.event_day = spec.activated == NEW_YEAR
    game = Game(
        starter_id=spec.host if spec.host is not None else BOT_ID,
        hard_mode=spec.host is None,
        status=GameStatus.SETUP,
    )
    session.add(game)
    session.flush()
    state.activate_game(session, game)
    assert game.glitch_key == spec.glitch
    assert game.glitch_seed == (SEED if spec.glitch else None)
    return game


def _finish(session: Session, game: Game, spec: ReplayGame, *, at: datetime | None = None) -> None:
    _Clock.current = at if at is not None else _at(spec.completed, 13)
    for pid in sorted(spec.guessers):
        guesses.log_guess(
            session,
            game,
            guesses.GuessRecord(pid, "synthetic guess", 1, pid == spec.winner),
        )
    if spec.winner is None:
        state.force_unsolved(game, cause="timeout")
        return
    if game.hard_mode:
        game.hard_mode_turn = spec.stage
    else:
        game.current_stage = state.STAGE_ORDER[spec.stage - 1]
    session.flush()
    state.force_win(session, game, winner_id=spec.winner)


def _economy_trace(case: str) -> tuple[ReplayGame, ...]:
    return tuple(
        replace(
            game,
            stage=min(game.stage, 2) if game.host is None else game.stage,
            clue_sharers=frozenset(),
        )
        for game in generate_games(SCENARIOS[case], SEED)
    )


def _assert_game_payments(session: Session, games: dict[int, ReplayGame]) -> None:
    expected_xp = {}
    expected_coins = {}
    for game_id, spec in games.items():
        for pid in spec.participants:
            reward = spec.reward(pid)
            expected_xp[game_id, pid] = reward.xp
            expected_coins[game_id, pid] = reward.coins
    xp: Counter[tuple[int | None, int]] = Counter()
    for game_id, pid, amount in session.execute(
        select(SeasonXp.game_id, SeasonXp.player_id, SeasonXp.amount).where(
            SeasonXp.source.in_((XpSource.WIN, XpSource.HOST, XpSource.FIRST_GUESS))
        )
    ):
        xp[game_id, pid] += amount
    coins: Counter[tuple[int | None, int | None]] = Counter()
    for game_id, pid, amount in session.execute(
        select(
            CurrencyTransfer.game_id, CurrencyTransfer.to_player_id, CurrencyTransfer.amount
        ).where(
            CurrencyTransfer.currency == Currency.SEASON,
            CurrencyTransfer.reason.in_(
                (
                    CurrencyReason.SEASON_WIN,
                    CurrencyReason.SEASON_HOST,
                    CurrencyReason.SEASON_FIRST_GUESS,
                )
            ),
        )
    ):
        coins[game_id, pid] += amount
    assert xp == expected_xp
    assert coins == expected_coins


def _assert_natural_awards(session: Session, season_id: int, replay: Replay) -> None:
    keys = {"marathon_medal", "true_ending_crystal"}
    expected = {
        (pid, f"newyear_1/trophy.{key}")
        for pid, player in replay.players.items()
        for key in player.trophies & keys
    }
    trophies = select(OwnedItem.player_id, OwnedItem.item_id).where(
        OwnedItem.season_id == season_id,
        OwnedItem.item_id.in_(f"newyear_1/trophy.{key}" for key in keys),
    )
    assert set(session.execute(trophies)) == expected

    payments = select(CurrencyTransfer.to_player_id, CurrencyTransfer.amount).where(
        CurrencyTransfer.season_id == season_id,
        CurrencyTransfer.reason == CurrencyReason.SEASON_GOAL,
        CurrencyTransfer.currency == Currency.SEASON,
    )
    assert list(session.execute(payments.order_by(CurrencyTransfer.to_player_id))) == [
        (pid, replay.players[pid].income["natural_80"])
        for pid in sorted(replay.players)
        if replay.players[pid].income["natural_80"]
    ]


@pytest.mark.parametrize("case", tuple(SCENARIOS))
def test_replay_matches_participation_and_game_awards(session, newyear, case, monkeypatch, draw):
    # Keep unrelated achievement evaluations out of the long economy replay.
    monkeypatch.setattr(achievements, "on_event", lambda _session, _event: None)
    replay = Replay(SimulationRandom(SEED))
    games = {}
    for spec in _economy_trace(case):
        replay.complete(spec)
        game = _start(session, spec, draw)
        assert game.season_id == newyear.id
        assert bool(game.event_day) == (spec.activated == NEW_YEAR)
        _finish(session, game, spec)
        games[game.id] = spec
    session.commit()
    completions = list(
        session.scalars(select(SeasonGameCompletion).order_by(SeasonGameCompletion.ordinal))
    )
    assert [row.ordinal for row in completions] == list(range(1, replay.ordinal + 1))
    assert [events.as_utc(row.completed_at).astimezone(MOSCOW).date() for row in completions] == [
        spec.completed for spec in games.values()
    ]
    participant_rows = set(
        session.execute(select(SeasonGameParticipant.game_id, SeasonGameParticipant.player_id))
    )
    assert participant_rows == {
        (game_id, pid) for game_id, spec in games.items() for pid in spec.participants
    }
    assert Counter(pid for _, pid in participant_rows) == {
        pid: len(player.games) for pid, player in replay.players.items()
    }
    _assert_game_payments(session, games)
    _assert_natural_awards(session, newyear.id, replay)


def test_late_timeout_after_restart_freezes_standings_and_converts(session, newyear, draw):
    final_day = END - timedelta(days=1)
    spec = ReplayGame(final_day, END, 1, frozenset())
    replay = Replay(SimulationRandom(SEED))
    replay.complete(spec)
    expected = replay.players[1]
    game_id = _start(session, spec, draw).id
    season_id = newyear.id
    lifecycle.advance(session, _at(END))
    assert newyear.status == SeasonStatus.CLOSING
    session.commit()
    session.expunge_all()

    game = session.get(Game, game_id)
    season = session.get(SeasonSchedule, season_id)
    assert game is not None
    assert season is not None
    _finish(session, game, spec)
    assert season.status == SeasonStatus.ENDED
    assert [(row.player_id, row.xp) for row in lifecycle.podium(session, season_id)] == [
        (1, expected.xp)
    ]
    assert wallet.balance(session, 1, season_id=season_id) == 0
    expected_conversion = conversion.Converted(1, expected.coins, expected.coins // 2)
    assert conversion.summary(session, season_id) == expected_conversion
    assert season_pass.xp_total(session, season_id, 1) == expected.xp
    assert lifecycle.advance(session, _at(END, 14)) == []
    assert conversion.summary(session, season_id) == expected_conversion
    trophies = {entry.key: entry for entry in cabinet(session, 1)}
    assert trophies["midnight_champion"].source == "final_standings"
    assert trophies["midnight_champion"].season_id == season_id


def test_all_nighter_correction_after_moscow_midnight_keeps_one_completion(session, newyear, draw):
    next_day = NEW_YEAR + timedelta(days=1)
    spec = ReplayGame(NEW_YEAR, next_day, 1, frozenset({2}), glitch="microsleep")
    game = _start(session, spec, draw)
    assert game.event_day
    _finish(session, game, spec)
    refinish(session, game, winner_id=2)

    completion = session.scalar(select(SeasonGameCompletion))
    assert completion is not None
    assert (completion.season_id, completion.ordinal) == (newyear.id, 1)
    assert events.as_utc(completion.completed_at).astimezone(MOSCOW).date() == next_day
    won = session.scalar(
        select(event_log.EventLog).where(
            event_log.EventLog.game_id == game.id,
            event_log.EventLog.event_type == EventType.GAME_WON,
        )
    )
    assert won is not None
    assert dispatch.on_event(session, events.to_event(won)) is dispatch.DispatchResult.DUPLICATE
    assert list(session.scalars(select(SeasonGameCompletion.ordinal))) == [1]
    credited = Counter(session.scalars(select(SeasonGameParticipant.player_id)))
    assert credited == {1: 1, 2: 1}
    _assert_game_payments(session, {game.id: replace(spec, winner=2, stage=1)})


@pytest.mark.parametrize("premium", [False, True])
def test_replay_claims_pass_tiers_and_renders_queued_rewards(session, newyear, premium, draw):
    run = registry.get(newyear.run_id)
    player = session.get(Player, 2)
    assert run is not None
    assert player is not None
    player.currency = 300
    if premium:
        assert season_pass.buy_premium(session, newyear, run, player) == []

    replay = Replay(SimulationRandom(SEED), premium=premium)
    spec = ReplayGame(START, START, 1, frozenset({2}), 2, 1)
    for _ in range(3):
        replay.complete(spec)
        _finish(session, _start(session, spec, draw), spec)

    expected = replay.players[2]
    actual = season_pass.row(session, newyear.id, 2)
    assert season_pass.xp_total(session, newyear.id, 2) == expected.xp
    assert actual.free_claimed == expected.tier
    assert actual.premium_claimed == (expected.tier if premium else 0)
    tier_coins = session.scalars(
        select(CurrencyTransfer.amount).where(
            CurrencyTransfer.currency == Currency.SEASON,
            CurrencyTransfer.reason == CurrencyReason.TIER_REWARD,
            CurrencyTransfer.to_player_id == 2,
        )
    )
    assert sum(tier_coins) == expected.income["normal_pass"] + expected.income["premium_pass"]
    notices = session.scalars(
        select(AnnouncementOutbox).where(
            AnnouncementOutbox.kind == OutboxKind.SEASON_TIER,
        )
    )
    grants = [
        grant
        for notice in notices
        if notice.payload["player_id"] == 2
        for grant in notice.payload["granted"]
    ]
    assert "Mandarin" in season_pass.notice_text(run, grants, "EN")
    assert "Мандарин" in season_pass.notice_text(run, grants, "RU")


@pytest.mark.parametrize(("offset", "multiplier"), [(-1, 2), (0, 3), (86399, 3), (86400, 2)])
def test_sleepy_glitch_payout_at_moscow_all_nighter_edges(
    session,
    newyear,
    draw,
    offset,
    multiplier,
):
    activated = _at(NEW_YEAR) + timedelta(seconds=offset)
    completed = activated + timedelta(seconds=1)
    spec = ReplayGame(activated.date(), completed.date(), 1, frozenset({2}), 2, 1, "dream_sequence")
    assert spec.multiplier == multiplier
    game = _start(session, spec, draw, at=activated)
    assert bool(game.event_day) == (multiplier == 3)
    _finish(session, game, spec, at=completed)

    receipt = session.get(SeasonGameCompletion, (newyear.id, game.id))
    assert receipt is not None
    assert events.as_utc(receipt.completed_at) == completed.astimezone(UTC)
    _assert_game_payments(session, {game.id: spec})

    replay = Replay(SimulationRandom(SEED))
    replay.complete(spec)
    expected = replay.players[2]
    assert objectives.done_keys(session, newyear.id, 2) == expected.objectives
    assert season_pass.xp_total(session, newyear.id, 2) == expected.xp
    assert wallet.balance(session, 2, season_id=newyear.id) == expected.coins


@pytest.fixture
def collectible_replay() -> Replay:
    return Replay(SimulationRandom(SEED))


def _collection_round(number: int) -> ReplayGame:
    day = START + timedelta(days=(number - 1) // 3)
    host, winner = (1, 2) if number <= 5 else (2, 1)
    glitch = GLITCHES[number - 6] if 6 <= number <= 9 else None
    if day == NEW_YEAR:
        glitch = GLITCHES[0]
    return ReplayGame(day, day, host, frozenset({winner}), winner, 1, glitch)


def _play_collection_games(
    session: Session, replay: Replay, draw: _GlitchDraw, rounds: range
) -> None:
    for number in rounds:
        spec = _collection_round(number)
        replay.complete(spec)
        _finish(session, _start(session, spec, draw), spec)


def _assert_album(session: Session, season_id: int, replay: Replay, player_id: int) -> None:
    player = replay.players[player_id]
    held = story_store.owned_cards(session, season_id, player_id)
    shared = {card for card in held if (card - 1) % 6 < 3}
    expected_shared = {
        offset * 6 + slot for offset in range(player.shared_sets) for slot in (1, 2, 3)
    }
    assert shared == expected_shared
    assert len(held - shared) == len(player.personal)


def _equip_both(session: Session, replay: Replay, pet: str) -> None:
    assert equip(replay.players[1], pet)
    assert companions.equip(session, 1, pet)


def test_album_replay_earns_eighteen_personal_cards_and_catches_up(
    session,
    newyear,
    draw,
    collectible_replay,
):
    replay = collectible_replay
    _play_collection_games(session, replay, draw, range(1, 18))
    _assert_album(session, newyear.id, replay, 1)
    assert len(replay.players[1].personal) == 17
    timeout = replace(_collection_round(18), winner=None, stage=0)
    replay.complete(timeout)
    game = _start(session, timeout, draw)
    _finish(session, game, timeout)
    _assert_album(session, newyear.id, replay, 1)
    assert len(replay.players[1].personal) == 18
    before_correction = story_store.owned_cards(session, newyear.id, 1)
    refinish(session, game, winner_id=1)
    assert story_store.owned_cards(session, newyear.id, 1) == before_correction
    assert not inventory.owns(session, 1, "newyear_1/companion.hoshi")
    assert not inventory.owns(session, 1, "newyear_1/trophy.animation_archive")

    replay.advance(CATCH_UP)
    _Clock.current = _at(CATCH_UP)
    lifecycle.advance(session, _Clock.current)
    _assert_album(session, newyear.id, replay, 1)
    assert len(story_store.owned_cards(session, newyear.id, 1)) == 36
    assert companions.collection(session, 1).owned == replay.players[1].pets
    assert inventory.owns(session, 1, "newyear_1/companion.hoshi")
    assert inventory.owns(session, 1, "newyear_1/trophy.animation_archive")
    assert not inventory.owns(session, 1, "newyear_1/trophy.marathon_medal")

    late = ReplayGame(CATCH_UP, CATCH_UP, 3, frozenset())
    replay.complete(late)
    _finish(session, _start(session, late, draw), late)
    assert len(replay.players[3].personal) == 2
    _assert_album(session, newyear.id, replay, 3)
    assert story_store.read_progress(session, newyear.id).games == replay.ordinal == 19


def test_companion_replay_uses_activation_snapshot_and_awards_bond_trophy(
    session,
    newyear,
    draw,
    collectible_replay,
):
    replay = collectible_replay
    assert not companions.equip(session, 1, "mochi")
    _play_collection_games(session, replay, draw, range(1, 2))
    assert companions.collection(session, 1).owned == {"mochi"}
    _equip_both(session, replay, "mochi")
    _play_collection_games(session, replay, draw, range(2, 6))
    assert companions.collection(session, 1).owned == {"mochi", "mikan"}

    spec = _collection_round(6)
    game = _start(session, spec, draw)
    replay.complete(spec)
    _equip_both(session, replay, "mikan")
    _finish(session, game, spec)
    assert participation.companions_for_game(session, newyear.id, game.id)[1] == (
        "newyear_1/companion.mochi"
    )
    assert companions.collection(session, 1).bonds == {"mochi": 5}
    _play_collection_games(session, replay, draw, range(7, 8))
    _equip_both(session, replay, "mochi")
    _play_collection_games(session, replay, draw, range(8, 32))
    assert companions.collection(session, 1).bonds == {"mochi": 29, "mikan": 1}
    assert not inventory.owns(session, 1, "newyear_1/trophy.bond_mochi")

    _play_collection_games(session, replay, draw, range(32, 33))
    expected = replay.players[1]
    collection = companions.collection(session, 1)
    assert collection.bonds == expected.bonds == {"mochi": 30, "mikan": 1}
    assert collection.owned == expected.pets == {"mochi", "mikan", "yuki", "glitch", "kotatsu"}
    trophies = {entry.key: entry for entry in cabinet(session, 1)}
    assert set(trophies) == expected.trophies
    assert trophies["bond_mochi"].source == "bond"
    assert trophies["bond_mochi"].season_id == newyear.id
