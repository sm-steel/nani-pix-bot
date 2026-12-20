"""Items earned by New Year companion bonds and club friendships."""

from nani_pix_bot.models.enums import CosmeticSlot as Slot
from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.services import i18n
from nani_pix_bot.services.ny27_social.catalogue import BOND_ACCESSORIES, FRIENDS, PETS


def _item(
    slot: Slot,
    key: str,
    locale: str,
    look: str | None = None,
    source: ItemSource = ItemSource.FRIENDSHIP,
) -> Item:
    return Item(
        f"{slot.value}.{key}",
        slot,
        look or key,
        {lang: i18n.t(locale, lang) for lang in ("EN", "RU")},
        frozenset({source}),
    )


def _pet(pet: str) -> tuple[Item, ...]:
    name = f"social.pet.{pet}.name"
    accessory = BOND_ACCESSORIES[pet]
    return (
        _item(Slot.COMPANION, pet, name, f"companions/{pet}/idle.png", ItemSource.STORY),
        _item(Slot.PET_INTERACTION, pet, name, f"companions/{pet}/special.png", ItemSource.BOND),
        _item(
            Slot.PET_ACCESSORY,
            accessory,
            f"social.accessory.{accessory}",
            f"companions/accessories/{accessory}.png",
            ItemSource.BOND,
        ),
        _item(Slot.PET_LOOK, pet, name, f"companions/{pet}/bond.png", ItemSource.BOND),
        _item(
            Slot.PORTRAIT, f"bond_{pet}", name, f"companions/{pet}/portrait.png", ItemSource.BOND
        ),
        _item(
            Slot.TROPHY,
            f"bond_{pet}",
            f"trophies.name.bond_{pet}",
            f"trophies/bond_{pet}.png",
            ItemSource.BOND,
        ),
    )


def _friend(who: str) -> tuple[Item, ...]:
    name = f"social.friend.{who}.name"
    return (
        _item(Slot.PORTRAIT, f"friend_{who}_signed", name, f"friends/{who}/signed.webp"),
        _item(Slot.PORTRAIT, f"friend_{who}", name, f"friends/{who}/portrait.webp"),
        _item(Slot.PORTRAIT, f"friend_{who}_framed", name, f"friends/{who}/portrait.webp"),
        _item(Slot.TITLE, f"friend_{who}", f"social.friend.{who}.title"),
    )


def social_items() -> tuple[Item, ...]:
    """Provide permanent social items independently of the shop and pass catalogue."""
    return (
        *(item for pet in PETS for item in _pet(pet)),
        *(item for who in FRIENDS for item in _friend(who)),
    )
