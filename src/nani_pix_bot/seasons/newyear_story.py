"""Registered Marathon milestones, ending cards and their rewards."""

from nani_pix_bot.models.enums import CosmeticSlot as Slot
from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.seasons.content import ContentEntry, ContentMilestone, RunContent, WeightedContent
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.seasons.newyear_catalogue import names
from nani_pix_bot.services.seasons.ending_album import ALBUM, ALBUM_ITEMS, CARDS
from nani_pix_bot.services.seasons.marathon import THRESHOLDS
from nani_pix_bot.services.seasons.story_content import scene

_MARATHON_ITEMS = {
    80: (
        Item(
            "title.all_nighter",
            Slot.TITLE,
            "",
            names("All-Nighter", "До рассвета"),
            frozenset({ItemSource.STORY}),
        ),
        Item(
            "trophy.marathon_medal",
            Slot.TROPHY,
            "trophies/marathon_medal.png",
            names("Marathon Medal", "Медаль марафона"),
            frozenset({ItemSource.TROPHY}),
        ),
    ),
    150: (
        Item(
            "trophy.true_ending_crystal",
            Slot.TROPHY,
            "trophies/true_ending_crystal.png",
            names("True Ending Crystal", "Кристалл настоящего финала"),
            frozenset({ItemSource.TROPHY}),
        ),
        Item(
            "room_furniture.poster.framed_group_picture",
            Slot.ROOM_FURNITURE,
            "clubroom/framed_group_picture.webp",
            names("Framed Group Picture", "Общее фото в рамке"),
            frozenset({ItemSource.STORY}),
        ),
    ),
}

_ALBUM_SOURCES = frozenset({ItemSource.ALBUM})
_ALBUM_REWARDS = {
    6: Item(
        "name_flair.popcorn", Slot.NAME_FLAIR, "🍿", names("Popcorn", "Попкорн"), _ALBUM_SOURCES
    ),
    12: Item(
        "profile_banner.clubroom",
        Slot.PROFILE_BANNER,
        "clubroom.jpg",
        names("Clubroom", "Клубная комната"),
        _ALBUM_SOURCES,
    ),
    18: Item(
        "host_frame.end_credits",
        Slot.HOST_FRAME,
        "end_credits",
        names("End Credits", "Финальные титры"),
        _ALBUM_SOURCES,
    ),
    24: Item("title.collector", Slot.TITLE, "", names("Collector", "Коллекционер"), _ALBUM_SOURCES),
    30: Item(
        "host_transition.film_strip",
        Slot.HOST_TRANSITION,
        "FILM_STRIP",
        names("Film Strip", "Киноплёнка"),
        _ALBUM_SOURCES,
    ),
    36: Item(
        "mascot_costume.first_sunrise",
        Slot.MASCOT_COSTUME,
        "first_sunrise",
        names("First Sunrise", "Первый рассвет"),
        _ALBUM_SOURCES,
    ),
}

_STORY_REWARDS = (
    *_ALBUM_REWARDS.values(),
    *(item for items in _MARATHON_ITEMS.values() for item in items),
)
REWARD_ITEMS = {item.key.rsplit(".", 1)[1]: item for item in _STORY_REWARDS}
STORY_ITEMS = (*ALBUM_ITEMS, *_STORY_REWARDS)


def _chapter(number: int) -> ContentEntry:
    en, ru = scene(number, "EN"), scene(number, "RU")
    return ContentEntry(f"marathon_chapter_{number}", names(en.title, ru.title), en.asset)


STORY_CONTENT = RunContent(
    entries=(
        *(_chapter(number) for number in range(1, len(THRESHOLDS) + 1)),
        *(ContentEntry(item.key, item.names, item.look) for item in ALBUM_ITEMS),
        *(
            ContentEntry(f"marathon_natural_{games}", items[0].names)
            for games, items in _MARATHON_ITEMS.items()
        ),
        *(
            ContentEntry(f"album_cards_{count}", item.names)
            for count, item in _ALBUM_REWARDS.items()
        ),
    ),
    milestones=tuple(
        ContentMilestone(games, f"marathon_chapter_{number}")
        for number, games in enumerate(THRESHOLDS, 1)
    ),
    drops={
        "album_personal": tuple(
            WeightedContent(card.item_key, 1) for card in CARDS if not card.shared
        )
    },
    rewards={
        **{
            f"marathon_chapter_{chapter}": tuple(
                card.item_key for card in group.cards if card.shared
            )
            for chapter, group in enumerate(ALBUM, 1)
        },
        **{
            f"marathon_natural_{games}": tuple(item.key for item in items)
            for games, items in _MARATHON_ITEMS.items()
        },
        **{f"album_cards_{count}": (item.key,) for count, item in _ALBUM_REWARDS.items()},
    },
)
