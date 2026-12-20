"""New Year trophy catalogue, award conditions and closing ties."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from nani_pix_bot.models.enums import CosmeticSlot, ItemSource
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.services.i18n import t

BOND_TROPHIES = {
    "mochi": "bond_mochi",
    "mikan": "bond_mikan",
    "yuki": "bond_yuki",
    "glitch": "bond_glitch",
    "kotatsu": "bond_kotatsu",
    "hoshi": "bond_hoshi",
}
BOND_TROPHY_THRESHOLD = 30


@dataclass(frozen=True)
class TrophyProgress:
    """Run-scoped distinct counts and natural milestone eligibility."""

    early_wins: int = 0
    active_days: int = 0
    objectives: int = 0
    participations: int = 0
    won_glitches: int = 0
    max_friendships: int = 0
    cards: int = 0
    pets: int = 0
    natural_80: bool = False
    natural_150: bool = False
    tip_recipients: int = 0
    hosts: int = 0


_Metric = Callable[[TrophyProgress], int]
_THRESHOLDS: tuple[tuple[str, _Metric, int], ...] = (
    ("golden_remote", lambda stats: stats.early_wins, 5),
    ("crystal_snow_globe", lambda stats: stats.active_days, 7),
    ("platinum_mandarin", lambda stats: stats.objectives, 10),
    ("last_cup_noodles", lambda stats: stats.participations, 15),
    ("broken_projector", lambda stats: stats.won_glitches, 4),
    ("golden_kotatsu", lambda stats: stats.max_friendships, 4),
    ("animation_archive", lambda stats: stats.cards, 36),
    ("companion_keeper", lambda stats: stats.pets, 6),
    ("marathon_medal", lambda stats: stats.natural_80, 1),
    ("true_ending_crystal", lambda stats: stats.natural_150, 1),
    ("new_year_memorial", lambda stats: stats.participations, 1),
)

_ENGRAVINGS: tuple[tuple[str, _Metric], ...] = (
    ("engraved_remote", lambda stats: stats.early_wins),
    ("engraved_coin", lambda stats: stats.tip_recipients),
    ("engraved_clapperboard", lambda stats: stats.hosts),
)

TROPHY_KEYS = (
    *(key for key, _, _ in _THRESHOLDS),
    "midnight_champion",
    *(key for key, _ in _ENGRAVINGS),
    *BOND_TROPHIES.values(),
)


def trophy_items(excluding: frozenset[str] = frozenset()) -> tuple[Item, ...]:
    """Provide cabinet items other than the bond trophies registered by companions."""
    return tuple(
        Item(
            f"trophy.{key}",
            CosmeticSlot.TROPHY,
            f"trophies/{key}.png",
            {lang: t(f"trophies.name.{key}", lang) for lang in ("EN", "RU")},
            frozenset({ItemSource.TROPHY}),
        )
        for key in TROPHY_KEYS
        if key not in BOND_TROPHIES.values() and f"trophy.{key}" not in excluding
    )


def cabinet_awards(progress: TrophyProgress) -> tuple[str, ...]:
    """Return all base trophies met by the supplied progress."""
    return tuple(key for key, metric, minimum in _THRESHOLDS if metric(progress) >= minimum)


def _positive_leaders(scores: Mapping[int, int]) -> list[int]:
    high = max(scores.values(), default=0)
    return sorted(player_id for player_id, score in scores.items() if score == high and score > 0)


def closing_awards(
    progress: Mapping[int, TrophyProgress], frozen_ranks: Mapping[int, int]
) -> tuple[tuple[int, str], ...]:
    """Return podium and engraved trophy owners at finalization."""
    podium = sorted(player_id for player_id, rank in frozen_ranks.items() if rank == 1)
    awards = [(player, "midnight_champion") for player in podium]
    for key, metric in _ENGRAVINGS:
        scores = {player_id: metric(stats) for player_id, stats in progress.items()}
        awards.extend((player_id, key) for player_id in _positive_leaders(scores))
    return tuple(awards)
