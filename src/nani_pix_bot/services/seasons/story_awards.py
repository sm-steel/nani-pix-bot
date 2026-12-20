"""Per-player album changes for chapter releases and credited participations."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date

from nani_pix_bot.services.seasons.ending_album import draw_cards, rewards_crossed, shared_cards
from nani_pix_bot.services.seasons.marathon import Progress, Release


@dataclass(frozen=True)
class Completion:
    """A recorded completion with only newly credited human participants."""

    game_id: int
    local_day: date
    new_participants: frozenset[int]


@dataclass(frozen=True)
class CardAward:
    """What this transition adds to one player's permanent album."""

    shared: tuple[int, ...]
    personal: tuple[int, ...]
    rewards: tuple[str, ...]


def _award(owned: Collection[int], shared: tuple[int, ...], personal: tuple[int, ...]) -> CardAward:
    added = tuple(card for card in shared if card not in owned)
    rewards = rewards_crossed(len(owned), len(owned) + len(added) + len(personal))
    return CardAward(added, personal, rewards)


def card_awards(
    progress: Progress,
    released: tuple[Release, ...],
    holdings: Mapping[int, Collection[int]],
    completion: Completion | None = None,
) -> dict[int, CardAward]:
    """Plan additions using the chapter state after releases and current card holdings."""
    newcomers = completion.new_participants if completion else frozenset()
    common = shared_cards(chapter for post in released for chapter in post.chapters)
    catch_up = shared_cards(progress.chapters) if newcomers else ()
    result = {}
    for player in sorted(holdings.keys() | newcomers):
        owned = holdings.get(player, ())
        if completion is not None and player in newcomers:
            award = _award(owned, catch_up, draw_cards(owned, completion.local_day))
        else:
            award = _award(owned, common, ())
        if award.shared or award.personal:
            result[player] = award
    return result
