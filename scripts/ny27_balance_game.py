"""Tagged gameplay input and role awards for the independent replay."""

from dataclasses import dataclass
from datetime import date

from .ny27_balance_rules import END, GLITCHES, NEW_YEAR, START, Reward


@dataclass(frozen=True)
class Game:
    """One tagged won or unsolved game in completion order, using synthetic IDs."""

    activated: date
    completed: date
    host: int | None
    guessers: frozenset[int]
    winner: int | None = None
    stage: int = 0
    glitch: str | None = None
    clue_sharers: frozenset[int] = frozenset()
    clue_buyers: frozenset[int] = frozenset()
    wrong_guessers: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        """Check dates and credited roles for a synthetic completion."""
        if not START <= self.activated < END or self.completed < self.activated:
            raise ValueError("game dates are outside the tagged activation range")
        if self.host in self.guessers or not self.wrong_guessers <= self.guessers:
            raise ValueError("game guessers have inconsistent roles")
        if self.winner is None and self.stage != 0:
            raise ValueError("unsolved game has a winning stage")
        if self.winner is not None and (
            self.winner not in self.guessers or self.stage not in range(1, 6)
        ):
            raise ValueError("winner must be a guesser with a stage from 1 to 5")
        if self.glitch not in (*GLITCHES, None) or (
            self.activated == NEW_YEAR and self.glitch is None
        ):
            raise ValueError("game glitch is invalid for its activation day")
        if not (self.clue_buyers | self.clue_sharers) <= self.guessers:
            raise ValueError("game clue actions require a guesser")

    @property
    def multiplier(self) -> int:
        """Return the single gameplay coin factor resolved at activation."""
        if self.activated == NEW_YEAR:
            return 3
        return 2 if self.glitch else 1

    @property
    def participants(self) -> frozenset[int]:
        """Return distinct human participants, including a human host."""
        return self.guessers if self.host is None else self.guessers | {self.host}

    def reward(self, pid: int) -> Reward:
        """Calculate role awards and multiply only gameplay coins."""
        if pid == self.host:
            hosting = Reward(5, 15) if self.winner is None else Reward(15, 25)
            return Reward(hosting.xp, hosting.coins * self.multiplier)
        if pid == self.winner:
            return Reward(65 - 10 * self.stage, 55 * self.multiplier)
        if pid in self.guessers:
            return Reward(5, 15 * self.multiplier)
        return Reward(0, 0)
