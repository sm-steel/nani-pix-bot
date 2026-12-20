"""Natural Marathon milestones and calendar-based chapter releases."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

THRESHOLDS = (0, 10, 25, 40, 60, 80, 100, 125, 150)
FINALE = 6
NEW_YEAR = date(2027, 1, 1)
CATCH_UP = date(2027, 1, 9)


@dataclass(frozen=True)
class Progress:
    """Natural game count and durable chapter grants for one schedule."""

    games: int
    chapters: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Release:
    """An ordered notification containing one scene or a catch-up recap."""

    chapters: tuple[int, ...]
    recap: bool = False


def releases(progress: Progress, local_day: date, *, started: bool = True) -> tuple[Release, ...]:
    """Plan missing chapter grants and their notifications in story order."""
    if not started:
        return ()
    missing = tuple(
        (chapter, threshold)
        for chapter, threshold in enumerate(THRESHOLDS, 1)
        if chapter not in progress.chapters
    )
    if local_day >= CATCH_UP:
        opening = (Release((1,)),) if 1 not in progress.chapters else ()
        main = tuple(chapter for chapter, _ in missing if 1 < chapter <= FINALE)
        recap = (Release(main, recap=True),) if main else ()
        return (
            opening
            + recap
            + tuple(
                Release((chapter,))
                for chapter, threshold in missing
                if chapter > FINALE and progress.games >= threshold
            )
        )
    return tuple(
        Release((chapter,))
        for chapter, threshold in missing
        if progress.games >= threshold and (chapter < FINALE or local_day >= NEW_YEAR)
    )


@dataclass(frozen=True)
class NaturalAward:
    """Rewards tied to a first natural crossing and its frozen contributors."""

    players: tuple[int, ...]
    items: tuple[str, ...]
    coins: int


def natural_award(ordinal: int, contributors: Iterable[int]) -> NaturalAward | None:
    """Return a milestone payout for a newly recorded completion ordinal."""
    if ordinal not in (80, 150):
        return None
    players = tuple(sorted(set(contributors)))
    if not players:
        return None
    if ordinal == 80:
        return NaturalAward(players, ("all_nighter", "marathon_medal"), 80)
    return NaturalAward(players, ("true_ending_crystal", "framed_group_picture"), 0)
