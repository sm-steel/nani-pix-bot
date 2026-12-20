"""The ordered ending card catalogue and acquisition rules."""

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from secrets import randbelow

from nani_pix_bot.models.enums import CosmeticSlot, ItemSource
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.seasons.marathon import CATCH_UP

_DOUBLE_DRAW_END = CATCH_UP + timedelta(days=1)
_NANI, _HINA, _REI, _SOUTA = "nani", "hina", "rei", "souta"
_CLUB = (_NANI, _HINA, _REI, _SOUTA)
_SETS = (
    ("clubroom", (_CLUB, (_HINA, _REI), _CLUB, (_SOUTA, _NANI), (_REI, _HINA), _CLUB)),
    ("snack_wars", ((_REI, _SOUTA), (_HINA, _NANI), (_NANI, _HINA), (_REI,), _CLUB, (_NANI,))),
    ("sleepyheads", ((_HINA,), (_REI,), _CLUB, (_SOUTA, _REI), (_HINA, _REI), (_NANI, _HINA))),
    ("genre_glitch", ((_NANI,), (_SOUTA,), _CLUB, (_HINA,), (_REI,), _CLUB)),
    ("midnight_wishes", (_CLUB, (_HINA, _REI), (_NANI, _SOUTA), (_HINA,), _CLUB, (_REI, _SOUTA))),
    ("first_sunrise", ((_REI, _HINA), (_SOUTA, _NANI), _CLUB, (_HINA, _REI), _CLUB, _CLUB)),
)


@dataclass(frozen=True)
class Card:
    """A stable catalogue slot and the characters shown in it."""

    number: int
    shared: bool
    characters: tuple[str, ...]

    @property
    def item_key(self) -> str:
        """Return the stable run-local inventory key."""
        return f"album_card.{self.number:02}"

    @property
    def asset(self) -> str:
        """Return the card's path relative to the run assets."""
        return f"album/{self.number:02}.webp"


@dataclass(frozen=True)
class CardSet:
    """One ordered album set, corresponding to a main story chapter."""

    key: str
    cards: tuple[Card, ...]


ALBUM = tuple(
    CardSet(
        key,
        tuple(Card(index * 6 + slot, slot <= 3, cast) for slot, cast in enumerate(casts, 1)),
    )
    for index, (key, casts) in enumerate(_SETS)
)
CARDS = tuple(card for group in ALBUM for card in group.cards)
ALBUM_ITEMS = tuple(
    Item(
        card.item_key,
        CosmeticSlot.ALBUM_CARD,
        card.asset,
        {lang: t(f"album.card.{card.number}", lang) for lang in ("EN", "RU")},
        frozenset({ItemSource.ALBUM}),
    )
    for card in CARDS
)
_PERSONAL = tuple(card.number for card in CARDS if not card.shared)
_REWARDS = ("popcorn", "clubroom", "end_credits", "collector", "film_strip", "first_sunrise")


def shared_cards(chapters: Iterable[int]) -> tuple[int, ...]:
    """Return the shared cards of released main chapters in catalogue order."""
    chapter_set = set(chapters)
    return tuple(
        card.number
        for chapter, group in enumerate(ALBUM, 1)
        if chapter in chapter_set
        for card in group.cards
        if card.shared
    )


def draw_cards(
    owned: Collection[int], local_day: date, *, choose: Callable[[int], int] = randbelow
) -> tuple[int, ...]:
    """Draw remaining personal cards for one new qualifying participation."""
    available = [number for number in _PERSONAL if number not in owned]
    limit = 2 if CATCH_UP <= local_day <= _DOUBLE_DRAW_END else 1
    return tuple(available.pop(choose(len(available))) for _ in range(min(limit, len(available))))


def rewards_crossed(before: int, after: int) -> tuple[str, ...]:
    """List every collectible earned by crossing an album ownership threshold."""
    return _REWARDS[before // 6 : after // 6]
