"""New Year visual items for the run, pass, album and shop catalogues."""

from types import MappingProxyType

from nani_pix_bot.models.enums import CosmeticSlot, RevealEffect
from nani_pix_bot.seasons.definition import Item


def _item(slot: CosmeticSlot, look: str, en: str, ru: str) -> Item:
    key = look.removesuffix(".jpg").lower()
    return Item(f"{slot.value}.{key}", slot, look, MappingProxyType({"EN": en, "RU": ru}))


def _banner(key: str, en: str, ru: str) -> Item:
    return _item(CosmeticSlot.PROFILE_BANNER, f"{key}.jpg", en, ru)


def _transition(effect: RevealEffect, en: str, ru: str) -> Item:
    return _item(CosmeticSlot.HOST_TRANSITION, effect.name, en, ru)


_FRAME = CosmeticSlot.HOST_FRAME
_WIN = CosmeticSlot.WIN_EFFECT

ITEMS = (
    _banner("winter_clubroom", "Winter Clubroom", "Зимняя клубная комната"),
    _banner("rooftop", "Rooftop", "Крыша"),
    _banner("clubroom", "Clubroom", "Клубная комната"),
    _banner("snowy_station", "Snowy Station", "Заснеженная станция"),
    _banner("midnight_city", "Midnight City", "Полуночный город"),
    _banner("snack_table", "Snack Table", "Столик для закусок"),
    _banner("winter_shrine", "Winter Shrine", "Зимнее святилище"),
    _item(_FRAME, "midnight_snack", "Midnight Snack", "Полуночный перекус"),
    _item(_FRAME, "vhs", "VHS", "VHS"),
    _item(_FRAME, "end_credits", "End Credits", "Финальные титры"),
    _item(_FRAME, "frosted_window", "Frosted Window", "Морозное окно"),
    _item(_FRAME, "tv_static", "TV Static", "Телепомехи"),
    _item(_FRAME, "festive_lights", "Festive Lights", "Праздничные огни"),
    _item(_WIN, "snowfall", "Snowfall", "Снегопад"),
    _item(_WIN, "sparkling_soda", "Sparkling Soda", "Газировка"),
    _item(_WIN, "midnight_fireworks", "Midnight Fireworks", "Полуночный фейерверк"),
    _item(_WIN, "confetti", "Confetti", "Конфетти"),
    _item(_WIN, "shooting_stars", "Shooting Stars", "Падающие звёзды"),
    _item(_WIN, "pixel_snowstorm", "Pixel Snowstorm", "Пиксельная метель"),
    _transition(RevealEffect.CHANNEL_SWITCH, "Channel Switch", "Смена канала"),
    _transition(RevealEffect.FILM_STRIP, "Film Strip", "Киноплёнка"),
    _transition(RevealEffect.PROJECTOR, "Projector", "Проектор"),
    _transition(RevealEffect.MANGA_PANELS, "Manga Panels", "Кадры манги"),
    _transition(RevealEffect.CURTAIN_CALL, "Curtain Call", "Выход на поклон"),
)

FRAME_KEYS = tuple(item.look for item in ITEMS if item.slot is _FRAME)
_BY_KEY = MappingProxyType({item.key: item for item in ITEMS})


def item(key: str) -> Item:
    """Resolve a local New Year item key to the renderer's catalogue entry."""
    return _BY_KEY[key]
