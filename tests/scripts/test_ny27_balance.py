"""Verify the offline report and independent economy and calendar rules."""

import json
from collections import Counter
from datetime import timedelta

import pytest

from scripts.ny27_balance import main, report
from scripts.ny27_balance_game import Game
from scripts.ny27_balance_replay import Replay
from scripts.ny27_balance_rules import (
    CATCH_UP,
    END,
    NEW_YEAR,
    START,
    Reward,
    SimulationRandom,
)
from scripts.ny27_balance_scenarios import SCENARIOS, generate_games, simulate


@pytest.mark.parametrize(
    ("case", "total", "observed"),
    [("sakura", 80, True), ("yokai", 90, True), ("quiet", 16, False), ("stretch", 150, False)],
)
def test_scenario_replays_supplied_daily_counts(case, total, observed):
    scenario = SCENARIOS[case]
    dates = scenario.dates()
    assert len(dates) == total
    assert scenario.observed is observed
    counts = Counter(dates)
    assert scenario.cumulative == tuple(
        sum(count for day, count in counts.items() if day <= START + timedelta(days=index))
        for index in range(len(scenario.cumulative))
    )
    assert generate_games(scenario, 539) == generate_games(scenario, 539)


def test_opening_half_day_and_exclusive_close_for_synthetic_pacing():
    quiet = SCENARIOS["quiet"]
    stretch = SCENARIOS["stretch"]
    assert len(quiet.cumulative) == len(stretch.cumulative) == 21
    assert (quiet.cumulative[0], quiet.cumulative[-1]) == (0, 16)
    assert (stretch.cumulative[0], stretch.cumulative[-1]) == (3, 150)
    assert quiet.dates()[-1] == stretch.dates()[-1] == END - timedelta(days=1)


@pytest.mark.parametrize(
    ("case", "count"), [("sakura", 1), ("yokai", 3), ("quiet", 0), ("stretch", 8)]
)
def test_projected_all_nighter_games_follow_new_calendar(case, count):
    games = generate_games(SCENARIOS[case], 539)
    all_nighter = [game for game in games if game.activated == NEW_YEAR]
    assert len(all_nighter) == count
    assert all(game.glitch and game.multiplier == 3 for game in all_nighter)


def test_yokai_and_sakura_inputs_are_separate_from_participants():
    assert SCENARIOS["sakura"].cumulative == (1, 5, 10, 16, 22, 32, 55, 60, 62, 73, 79, 80)
    assert SCENARIOS["yokai"].cumulative == (
        12,
        16,
        36,
        45,
        57,
        70,
        74,
        76,
        77,
        78,
        82,
        85,
        88,
        89,
        90,
    )


@pytest.mark.parametrize(("stage", "xp"), tuple(enumerate((55, 45, 35, 25, 15), start=1)))
def test_win_xp_and_coins_with_first_guess(stage, xp):
    game = Game(NEW_YEAR, NEW_YEAR, 2, frozenset({1}), 1, stage, "microsleep")
    assert game.reward(1) == (xp, 165)


def test_only_gameplay_coins_are_multiplied_at_activation():
    glitch = "dream_sequence"
    done = NEW_YEAR + timedelta(days=1)
    replay = Replay(SimulationRandom(1))
    replay.complete(Game(START, START, None, frozenset({1}), 1, 1, glitch))
    replay.complete(Game(NEW_YEAR, done, 2, frozenset({1}), 1, 1, glitch))
    winner = replay.players[1]
    assert winner.income["games"] == 55 * (2 + 3)
    assert winner.income["objectives"] == 85
    assert winner.income["normal_pass"] == 50
    assert winner.xp == 205
    assert winner.days == {START, done}
    assert "new_calendar" not in winner.flags
    assert replay.players[2].income["games"] == 75


def test_never_stack_regular_glitch_and_new_year_factor():
    with pytest.raises(ValueError, match="game glitch"):
        Game(NEW_YEAR, NEW_YEAR, None, frozenset())
    assert Game(NEW_YEAR, NEW_YEAR, None, frozenset(), glitch="microsleep").multiplier == 3
    assert Game(START, START, None, frozenset()).multiplier == 1
    assert Game(START, START, None, frozenset(), glitch="microsleep").multiplier == 2


def test_premium_pass_thresholds_and_coins():
    games = tuple(Game(START, START, None, frozenset({1}), 1, 1) for _ in range(10))
    normal, premium = Replay(SimulationRandom(1)), Replay(SimulationRandom(1), premium=True)
    for game in games:
        normal.complete(game)
        premium.complete(game)
    free, paid = normal.players[1], premium.players[1]
    assert free.xp == paid.xp
    assert free.tier == paid.tier == 12
    assert free.income["normal_pass"] == paid.income["normal_pass"] == 130
    assert paid.income["premium_pass"] == paid.coins - free.coins == 80
    assert paid.income["games"] == free.income["games"] == 550
    assert paid.income["objectives"] == free.income["objectives"]


def test_independent_paired_arms_preserve_gameplay_results():
    games = generate_games(SCENARIOS["yokai"], 539)
    normal = simulate(games, 539, premium=False)
    premium = simulate(games, 539, premium=True)
    for pid, free in normal.players.items():
        paid = premium.players[pid]
        assert free.games == paid.games
        assert free.personal == paid.personal
        assert free.xp == paid.xp
        assert free.trophies == paid.trophies
        assert paid.purchases.total() >= free.purchases.total()
        assert paid.coins == paid.income.total() - paid.spent


def test_personal_album_needs_18_games_without_catch_up():
    replay = Replay(SimulationRandom(539))
    game = Game(START, START, None, frozenset({1}))
    for _ in range(17):
        replay.complete(game)
    player = replay.players[1]
    assert len(player.personal) == 17
    assert "private_collection" not in player.unlocks()
    replay.complete(game)
    assert player.personal == set(range(18))
    assert "private_collection" in player.unlocks()
    replay.advance(CATCH_UP)
    assert player.cards == 36
    assert replay.ordinal == 18
    assert "all_nighter" not in player.flags
    assert "marathon_medal" not in player.trophies


def test_personal_catch_up_uses_completion_and_stops_after_window():
    replay = Replay(SimulationRandom(539))
    before = CATCH_UP - timedelta(days=1)
    replay.complete(Game(before, CATCH_UP, None, frozenset({1})))
    replay.complete(Game(END - timedelta(days=1), END, 1, frozenset()))
    assert len(replay.players[1].personal) == 3


def test_banked_shared_cards_and_contributor_cutoffs():
    replay = Replay(SimulationRandom(1))
    replay.complete(Game(START, START, 1, frozenset()))
    for _ in range(79):
        replay.complete(Game(START, START, None, frozenset()))
    assert replay.players[1].shared_sets == 5
    replay.advance(NEW_YEAR)
    assert replay.players[1].shared_sets == 6
    replay.complete(Game(NEW_YEAR, NEW_YEAR, 2, frozenset(), glitch="microsleep"))
    assert replay.players[1].income["natural_80"] == 80
    assert "marathon_medal" in replay.players[1].trophies
    assert replay.players[2].shared_sets == 6
    assert "marathon_medal" not in replay.players[2].trophies
    assert replay.players[2].income["natural_80"] == 0


def test_same_seed_report_and_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["ny27_balance", "--case", "quiet", "--trials", "2"])
    main()
    output = json.loads(capsys.readouterr().out)
    assert output == json.loads(json.dumps(report(("quiet",), 539, 2)))
    assert output["model"]["window"] == {
        "starts_at": "2026-12-21T12:00:00+03:00",
        "ends_at_exclusive": "2027-01-11T00:00:00+03:00",
    }
    assert output["cases"]["quiet"]["input"]["all_nighter_games"] == 0
    stats = output["cases"]["quiet"]["normal"]
    assert stats["trophy_recipient_counts"]["marathon_medal"] == 0
    assert stats["percentiles"]["personal_cards"]["max"] <= 18


def test_report_rejects_empty_sampling():
    with pytest.raises(ValueError, match="trials"):
        report(("quiet",), 539, 0)


def test_one_fortune_per_day_and_pass_funding():
    replay = Replay(SimulationRandom(1), premium=True)
    replay.complete(Game(START, START, 1, frozenset()))
    player = replay.players[1]
    assert player.highest_bond_level == 1
    player.draw_fortune(START, 0.10)
    player.draw_fortune(START, 0.10)
    assert player.income["fortunes"] == 30
    assert player.clue_tickets == 1
    player.credit("test_xp", Reward(450, 0))
    assert player.clue_tickets == 2
    assert player.income["premium_pass"] == 80
