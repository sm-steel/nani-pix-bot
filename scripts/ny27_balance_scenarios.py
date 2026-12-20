"""Moscow-local pacing inputs and a seeded synthetic participant policy."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from random import Random

from .ny27_balance_actions import (
    Room,
    buy_cheapest,
    equip,
    equip_accessory,
    save_room,
    settle_actions,
)
from .ny27_balance_game import Game
from .ny27_balance_replay import Replay
from .ny27_balance_rules import (
    END,
    END_AT,
    GLITCHES,
    MOSCOW,
    NEW_YEAR,
    START,
    START_AT,
    WRONG_GUESSES_BEFORE_WIN,
    SimulationRandom,
)

ATTENDANCE = (0.80,) * 4 + (0.40,) * 4 + (0.12,) * 4
SOLVE_RATE = 0.88
HUMAN_HOST_RATE = 0.82
STAGE_WEIGHTS = (35, 25, 18, 13, 9)
CLUE_SHARE_RATE = 0.20
GIFT_SEND_RATE = 0.50


@dataclass(frozen=True)
class Scenario:
    """Cumulative completed games on successive Moscow days."""

    cumulative: tuple[int, ...]
    observed: bool = False

    def dates(self) -> tuple[date, ...]:
        """Map daily count deltas onto the New Year calendar."""
        return tuple(
            START + timedelta(days=offset)
            for offset, (before, after) in enumerate(pairwise((0, *self.cumulative)))
            for _ in range(after - before)
        )


def _paced_total(total: int) -> Scenario:
    midnight = datetime.combine(START, time.min, tzinfo=MOSCOW)
    duration = END_AT - START_AT
    return Scenario(
        tuple(
            total * (midnight + timedelta(days=day) - START_AT) // duration
            for day in range(1, (END - START).days + 1)
        )
    )


SCENARIOS = {
    "sakura": Scenario((1, 5, 10, 16, 22, 32, 55, 60, 62, 73, 79, 80), observed=True),
    "yokai": Scenario((12, 16, 36, 45, 57, 70, 74, 76, 77, 78, 82, 85, 88, 89, 90), observed=True),
    "quiet": _paced_total(16),
    "stretch": _paced_total(150),
}


def generate_games(scenario: Scenario, seed: int) -> tuple[Game, ...]:
    """Generate an anonymous completion trace that either pass arm can replay."""
    rng = SimulationRandom(seed)
    weights = dict(enumerate(ATTENDANCE, start=1))
    return tuple(_generate_game(rng, day, weights) for day in scenario.dates())


def _generate_game(rng: Random, day: date, weights: dict[int, float]) -> Game:
    ids = list(weights)
    host = None
    if rng.random() < HUMAN_HOST_RATE:
        host = rng.choices(ids, weights=list(weights.values()))[0]
    attending = [pid for pid in ids if pid != host and rng.random() < weights[pid]]
    guessers = frozenset(rng.sample(attending, min(len(attending), 10)))
    winner = rng.choice(sorted(guessers)) if guessers and rng.random() < SOLVE_RATE else None
    stage, wrong = _guess_outcome(rng, guessers, winner)
    glitch = rng.choice(GLITCHES) if day == NEW_YEAR or rng.random() < 0.30 else None
    sharers = frozenset(pid for pid in sorted(guessers) if rng.random() < CLUE_SHARE_RATE)
    return Game(
        day, day, host, guessers, winner, stage, glitch, clue_sharers=sharers, wrong_guessers=wrong
    )


def _guess_outcome(
    rng: Random,
    guessers: frozenset[int],
    winner: int | None,
) -> tuple[int, frozenset[int]]:
    if winner is None:
        return 0, guessers
    wrong = guessers - {winner}
    weights = [
        weight if capacity >= len(wrong) else 0
        for weight, capacity in zip(STAGE_WEIGHTS, WRONG_GUESSES_BEFORE_WIN, strict=True)
    ]
    stage = rng.choices(range(1, 6), weights=weights)[0]
    if len(wrong) < WRONG_GUESSES_BEFORE_WIN[stage - 1] and rng.random() < 0.5:
        wrong |= {winner}
    return stage, wrong


def simulate(games: tuple[Game, ...], seed: int, *, premium: bool) -> Replay:
    """Replay one pass arm with seeded fortunes and an explicit spending policy."""
    replay = Replay(SimulationRandom(seed), premium=premium)
    choices = SimulationRandom(seed + 1)
    for game in games:
        replay.complete(game)
        for pid in sorted(game.participants):
            _interact(replay, pid, choices)
    replay.close()
    return replay


def _interact(replay: Replay, pid: int, choices: Random) -> None:
    player = replay.players[pid]
    first_today = replay.day not in player.fortunes
    if first_today:
        player.draw_fortune(replay.day, choices.random())
        buy_cheapest(player, replay.day)
    if player.active_pet is None and equip(player, "mochi"):
        save_room(player, Room())
    equip_accessory(player)
    settle_actions(player)
    recipients = sorted(replay.players.keys() - {pid})
    if recipients and choices.random() < GIFT_SEND_RATE:
        recipient = choices.choice(recipients)
        if replay.send_gift(pid, recipient):
            replay.open_gift(recipient)
