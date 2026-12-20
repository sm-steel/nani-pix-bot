"""Fold persisted New Year achievement evidence into threshold values."""

from collections.abc import Iterable
from dataclasses import dataclass, field

Evidence = dict[str, int | list[str]]
PlayerEvidence = dict[int, Evidence]
StoredEvidence = dict[str, Evidence]


def distinct(facts: Evidence, key: str, values: Iterable[str | int]) -> None:
    """Record stable identifiers whose distinct count is progress."""
    facts[key] = sorted({str(value) for value in values})


@dataclass
class _PlayerProgress:
    scores: dict[str, int] = field(default_factory=dict)
    tokens: dict[str, set[str]] = field(default_factory=dict)

    def add(self, evidence: Evidence) -> None:
        for key, value in evidence.items():
            if isinstance(value, int):
                self.scores[key] = max(value, self.scores.get(key, 0))
            else:
                self.tokens.setdefault(key, set()).update(value)

    def paired(self, first: str, second: str) -> int:
        return int(not self.tokens.get(first, set()).isdisjoint(self.tokens.get(second, set())))

    def ordinals(self, key: str) -> set[int]:
        return {int(number) for number in self.tokens.get(key, ())}


def _play_scores(player: _PlayerProgress, reached_game: int) -> dict[str, int]:
    games, wins, hosts = (player.ordinals(key) for key in ("marathon_runner", "_wins", "club_host"))
    previous = {number - 1 for number in wins}
    days = player.tokens.get("club_regular", ())
    return {
        "snack_break": int(any(number <= 10 for number in games)),
        "front_row": int(25 in games),
        "overtime": int(any(number > 80 for number in games)),
        "all_nighter": int(reached_game >= 80 and any(number <= 80 for number in games)),
        "post_credits": int(bool(games & {100, 125})),
        "the_real_ending": int(reached_game >= 150 and any(number <= 150 for number in games)),
        "back_to_back": int(not previous.isdisjoint(wins)),
        "plot_twist": int(not previous.isdisjoint(hosts)),
        "perfect_timing": sum(day[5:] in {"12-31", "01-01"} for day in days),
        "lucky_dream": player.paired("_great_blessing_days", "_dream_win_days"),
        "return_to_sender": player.paired("gift_exchange", "_gift_senders"),
    }


def values(
    rows: Iterable[tuple[int | None, StoredEvidence]], player_ids: set[int] | None = None
) -> dict[int, dict[str, int]]:
    """Calculate progress from completed actions, optionally for selected players."""
    progress: dict[int, _PlayerProgress] = {}
    reached_game = 0
    for ordinal, row in rows:
        reached_game = max(reached_game, ordinal or 0)
        for raw_id, evidence in row.items():
            player_id = int(raw_id)
            if player_ids is None or player_id in player_ids:
                progress.setdefault(player_id, _PlayerProgress()).add(evidence)
    return {
        player_id: {
            **player.scores,
            **{key: len(tokens) for key, tokens in player.tokens.items()},
            **_play_scores(player, reached_game),
        }
        for player_id, player in progress.items()
    }
