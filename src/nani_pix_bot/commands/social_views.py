"""Localized private menus for New Year companions and club friends."""

from dataclasses import dataclass

from sqlalchemy.orm import Session
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from nani_pix_bot.services import i18n
from nani_pix_bot.services.ny27_social import companions, friendship
from nani_pix_bot.services.ny27_social.catalogue import (
    BOND,
    FRIENDS,
    FRIENDSHIP,
    PETS,
    UNLOCKS,
    level,
)

PREFIX = "ny-social:"
DESTINATIONS = ("companions", "friends")


@dataclass(frozen=True)
class Panel:
    """A text menu and its owner-bound controls."""

    text: str
    keyboard: InlineKeyboardMarkup


def button(label: str, owner: int, action: str) -> InlineKeyboardButton:
    """Bind the callback to the player who opened the panel."""
    return InlineKeyboardButton(label, callback_data=f"{PREFIX}{owner}:{action}")


def links(owner: int, lang: str) -> list[InlineKeyboardButton]:
    """Open the two collections from a member's private profile or inventory."""
    return [button(i18n.t(f"social.{feature}", lang), owner, feature) for feature in DESTINATIONS]


def _pet_state(pet: str, view: companions.Collection, lang: str) -> str:
    key = "active" if pet == view.active else "owned" if pet in view.owned else "locked"
    return i18n.t(f"social.{key}", lang)


def _pet_name(pet: str, lang: str) -> str:
    return i18n.t(f"social.pet.{pet}.name", lang)


def pet_list(session: Session, owner: int, lang: str) -> Panel:
    """Show all six pet slots even before the first unlock."""
    view = companions.collection(session, owner)
    rows = [
        [
            button(
                i18n.t(
                    "social.pet.line",
                    lang,
                    name=_pet_name(pet, lang),
                    state=_pet_state(pet, view, lang),
                ),
                owner,
                f"pet:{pet}",
            )
        ]
        for pet in PETS
    ]
    return Panel(i18n.t("social.companions", lang), InlineKeyboardMarkup(rows))


def _pet_buttons(
    owner: int, pet: str, view: companions.Collection, lang: str, accessories: tuple[str, ...]
) -> list[list[InlineKeyboardButton]]:
    if pet not in view.owned:
        return []
    active = pet == view.active
    rank = level(view.bonds.get(pet, 0), BOND)
    controls = [("unequip", "equip:off")] if active else [("equip", f"equip:{pet}")]
    if rank >= 2:
        controls.append(("interact", f"play:{pet}"))
    if rank >= 5:
        controls.append(("portrait", f"portrait:{pet}"))
    if active:
        controls.extend(_look_controls(view, rank))
    rows = [[button(i18n.t(f"social.{label}", lang), owner, action)] for label, action in controls]
    if active:
        for accessory in accessories:
            name = i18n.t(f"social.accessory.{accessory}", lang)
            label = i18n.t("social.use_accessory", lang, name=name)
            rows.append([button(label, owner, f"accessory:{accessory}")])
    return rows


def _look_controls(view: companions.Collection, rank: int) -> list[tuple[str, str]]:
    controls = [("show", "hide:off")] if view.hidden else [("hide", "hide:on")]
    if view.accessory:
        controls.append(("remove_accessory", "accessory:off"))
    if rank >= 4:
        controls.append(("standard", "look:off") if view.special else ("special", "look:on"))
    return controls


def pet_detail(session: Session, owner: int, pet: str, lang: str) -> Panel:
    """Show an acquisition source and the pet's separately earned bond."""
    view = companions.collection(session, owner)
    text = i18n.t(
        "social.pet.detail",
        lang,
        name=_pet_name(pet, lang),
        state=_pet_state(pet, view, lang),
        source=i18n.t(f"social.pet.{pet}.source", lang),
        progress=min(view.unlocks[pet], UNLOCKS[pet]),
        target=UNLOCKS[pet],
    )
    if pet in view.owned:
        text += "\n\n" + i18n.t("social.pet.bond", lang, points=view.bonds.get(pet, 0))
    accessories = companions.accessories(session, owner, pet) if pet == view.active else ()
    if pet == view.active and not accessories:
        text += "\n\n" + i18n.t("social.pet.no_accessories", lang)
    rows = _pet_buttons(owner, pet, view, lang, accessories)
    rows.append([button(i18n.t("social.back", lang), owner, "companions")])
    return Panel(text, InlineKeyboardMarkup(rows))


def _friend_line(who: str, points: int, lang: str) -> str:
    rank = level(points, FRIENDSHIP)
    return i18n.t(
        "social.friend.line",
        lang,
        name=i18n.t(f"social.friend.{who}.name", lang),
        rank=i18n.t(f"social.friend.rank{rank}", lang),
        points=points,
    )


def friend_list(session: Session, owner: int, lang: str) -> Panel:
    """Show the four club members in cast order."""
    scores = friendship.scores(session, owner)
    rows = [
        [button(_friend_line(who, scores[who], lang), owner, f"friend:{who}")] for who in FRIENDS
    ]
    return Panel(i18n.t("social.friends", lang), InlineKeyboardMarkup(rows))


def friend_detail(session: Session, owner: int, who: str, lang: str) -> Panel:
    """Offer replay buttons for the scenes this player has earned."""
    points = friendship.scores(session, owner)[who]
    rank = level(points, FRIENDSHIP)
    text = _friend_line(who, points, lang)
    if rank < len(FRIENDSHIP):
        text += "\n" + i18n.t("social.friend.next", lang, points=FRIENDSHIP[rank])
    rows = [
        [button(i18n.t(f"social.friend.chapter{chapter}", lang), owner, f"scene:{who}:{chapter}")]
        for chapter in range(1, rank + 1)
    ]
    if rank >= 5:
        title = i18n.t(f"social.friend.{who}.title", lang)
        rows.append(
            [button(i18n.t("social.friend.equip_title", lang, title=title), owner, f"title:{who}")]
        )
        rows.append([button(i18n.t("social.friend.framed", lang), owner, f"framed:{who}")])
    rows.append([button(i18n.t("social.back", lang), owner, "friends")])
    return Panel(text, InlineKeyboardMarkup(rows))
