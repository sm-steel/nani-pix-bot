"""Pass cosmetics and shop stock for One More Episode!."""

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from nani_pix_bot.models.enums import CosmeticSlot as Slot
from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.seasons.definition import Item, ShopOffer
from nani_pix_bot.seasons.newyear_visuals import item as visual


def names(en: str, ru: str) -> Mapping[str, str]:
    """Pair the English and Russian display names."""
    return MappingProxyType({"EN": en, "RU": ru})


def _item(slot: Slot, key: str, en: str, ru: str, look: str | None = None) -> Item:
    return Item(f"{slot.value}.{key}", slot, look or key, names(en, ru))


PASS_ITEMS = (
    _item(Slot.NAME_FLAIR, "mandarin", "Mandarin", "Мандарин", "🍊"),
    _item(Slot.GUESS_REACTION, "sleepy", "Sleepy", "Сонная реакция", "😴"),
    visual("host_frame.midnight_snack"),
    visual("host_frame.vhs"),
    visual("win_effect.snowfall"),
    visual("win_effect.sparkling_soda"),
    visual("win_effect.midnight_fireworks"),
    visual("host_transition.channel_switch"),
    visual("profile_banner.rooftop"),
    visual("profile_banner.winter_clubroom"),
    _item(Slot.TITLE, "one_more_episode", "One More Episode", "Ещё одну серию"),
    _item(Slot.MASCOT_COSTUME, "pajama_party", "Pajama Party", "Пижамная вечеринка"),
    _item(Slot.MASCOT_COSTUME, "magical_girl", "Magical Girl", "Девочка-волшебница"),
    _item(Slot.MASCOT_COSTUME, "sleepy_cat", "Sleepy Cat", "Сонная кошка"),
    _item(Slot.MASCOT_COSTUME, "detective", "Detective", "Детектив"),
    _item(Slot.MASCOT_COSTUME, "mecha_pilot", "Mecha Pilot", "Пилот мехи"),
    _item(Slot.MASCOT_COSTUME, "new_year_idol", "New Year Idol", "Новогодний айдол"),
)

_COSMETICS = (
    (
        25,
        (
            _item(Slot.NAME_FLAIR, "snowflake", "Snowflake", "Снежинка", "❄️"),
            _item(Slot.NAME_FLAIR, "hot_tea", "Hot Tea", "Горячий чай", "🍵"),
            _item(Slot.NAME_FLAIR, "rice_cake", "Rice Cake", "Моти", "🍡"),
            _item(Slot.NAME_FLAIR, "film_reel", "Film Reel", "Киноплёнка", "🎞️"),
            _item(Slot.NAME_FLAIR, "lucky_bag", "Lucky Bag", "Мешочек удачи", "🛍️"),
        ),
    ),
    (
        35,
        (
            _item(Slot.GUESS_REACTION, "yawn", "Yawn", "Зевок", "🥱"),
            _item(Slot.GUESS_REACTION, "shocked_cat", "Shocked Cat", "Кот в шоке", "😱"),
            _item(Slot.GUESS_REACTION, "melting", "Melting", "Таю", "🥴"),
            _item(Slot.GUESS_REACTION, "sparkles", "Sparkles", "Блёстки", "🤩"),
        ),
    ),
    (
        60,
        (
            _item(Slot.TITLE, "subtitle_reader", "Subtitle Reader", "Знаток субтитров"),
            _item(Slot.TITLE, "professional_sleeper", "Professional Sleeper", "Мастер сна"),
            _item(Slot.TITLE, "club_president", "Club President", "Глава клуба"),
        ),
    ),
    (
        75,
        (
            visual("host_frame.frosted_window"),
            visual("host_frame.tv_static"),
            visual("host_frame.festive_lights"),
        ),
    ),
    (
        90,
        (
            visual("profile_banner.snowy_station"),
            visual("profile_banner.midnight_city"),
            visual("profile_banner.snack_table"),
            visual("profile_banner.winter_shrine"),
        ),
    ),
    (
        100,
        (
            visual("win_effect.confetti"),
            visual("win_effect.shooting_stars"),
            visual("win_effect.pixel_snowstorm"),
            visual("host_transition.projector"),
            visual("host_transition.manga_panels"),
            visual("host_transition.curtain_call"),
        ),
    ),
    (
        120,
        (
            _item(Slot.MASCOT_COSTUME, "festive_kimono", "Festive Kimono", "Праздничное кимоно"),
            _item(Slot.MASCOT_COSTUME, "snowboarder", "Snowboarder", "Сноубордистка"),
        ),
    ),
)


def _furniture(slot: str, key: str, en: str, ru: str) -> Item:
    return _item(Slot.ROOM_FURNITURE, f"{slot}.{key}", en, ru, f"rooms/{slot}/{key}.png")


_FURNITURE = (
    (
        40,
        (
            _furniture("wallpaper", "indigo", "Indigo Wallpaper", "Обои цвета индиго"),
            _furniture("floor", "tatami", "Tatami", "Татами"),
            _furniture("table", "low_table", "Low Table", "Низкий стол"),
            _furniture("seating", "beanbag", "Beanbag", "Кресло-мешок"),
            _furniture("screen", "projector", "Projector", "Проектор"),
            _furniture("shelf", "manga", "Manga Shelf", "Полка для манги"),
            _furniture("light", "stars", "Star Lights", "Звёздная гирлянда"),
            _furniture("decor", "bonsai", "Bonsai", "Бонсай"),
            _furniture("bed", "cloud", "Cloud Bed", "Лежанка-облако"),
            _furniture("seasonal", "mandarin_bowl", "Mandarin Bowl", "Миска мандаринов"),
        ),
    ),
    (
        100,
        (
            _furniture("wallpaper", "sunrise", "Sunrise Wallpaper", "Обои «Рассвет»"),
            _furniture("table", "kotatsu", "Kotatsu", "Котацу"),
        ),
    ),
)

_ACCESSORIES = (
    ("mochi", "beret", "Beret", "Берет"),
    ("mikan", "leaf_crown", "Leaf Crown", "Венок из листьев"),
    ("yuki", "mittens", "Mittens", "Варежки"),
    ("glitch", "visor", "Visor", "Визор"),
    ("kotatsu", "cape", "Cape", "Накидка"),
    ("hoshi", "halo", "Halo", "Нимб"),
)

_STOCK = (
    *_COSMETICS,
    *_FURNITURE,
    (
        60,
        tuple(
            _item(Slot.PET_ACCESSORY, key, en, ru, f"companions/accessories/{key}.png")
            for _, key, en, ru in _ACCESSORIES
        ),
    ),
)
SHOP_ITEMS = tuple(
    replace(item, sources=frozenset({ItemSource.SHOP})) for _, items in _STOCK for item in items
)
SHOP = (
    *(ShopOffer.item(item.key, price) for price, items in _STOCK for item in items),
    ShopOffer.clue_ticket(45, 2),
)

ALBUM_VISUALS = MappingProxyType(
    {
        12: replace(visual("profile_banner.clubroom"), sources=frozenset({ItemSource.ALBUM})),
        18: replace(visual("host_frame.end_credits"), sources=frozenset({ItemSource.ALBUM})),
        30: replace(visual("host_transition.film_strip"), sources=frozenset({ItemSource.ALBUM})),
    }
)
