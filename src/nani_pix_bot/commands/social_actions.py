"""Validated companion controls and private friendship replay requests."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from nani_pix_bot.commands import social_views as views
from nani_pix_bot.services import i18n
from nani_pix_bot.services.ny27_social import companions, friendship
from nani_pix_bot.services.ny27_social.art import CompanionArt, Pose
from nani_pix_bot.services.ny27_social.catalogue import BOND, FRIENDS, PETS, level


@dataclass(frozen=True)
class Action:
    """The operation and content keys carried by a private menu button."""

    kind: str
    key: str | None
    chapter: int | None


@dataclass(frozen=True)
class Replay:
    """Text and optional art for an explicit private replay."""

    text: str
    art: Path | CompanionArt | None = None
    portrait: bool = False
    framed: bool = False


def collection_menu(session: Session, owner: int, view: str, lang: str) -> views.Panel:
    """Show the requested private collection."""
    return (views.pet_list if view == "companions" else views.friend_list)(session, owner, lang)


def _pet_replay(session: Session, owner: int, pet: str, action: str, lang: str) -> Replay | None:
    view = companions.collection(session, owner)
    portrait = action == "portrait"
    if pet not in view.owned or level(view.bonds.get(pet, 0), BOND) < (5 if portrait else 2):
        return None
    look = CompanionArt(pet, Pose.SPECIAL, view.accessory if view.active == pet else None)
    key = f"social.pet.{pet}.{'name' if portrait else 'play'}"
    return Replay(i18n.t(key, lang), look, portrait)


def _friend_replay(
    session: Session, owner: int, who: str, chapter: int, lang: str
) -> Replay | None:
    scene = friendship.scene(session, owner, who, chapter, lang)
    if scene is None:
        return None
    suffix = "\n\n" + i18n.t("social.friend.room", lang) if chapter == 4 else ""
    return Replay(scene.caption + suffix, scene.art)


def _change(session: Session, owner: int, action: str, key: str, lang: str) -> views.Panel | None:
    if action == "equip":
        applied = companions.equip(session, owner, None if key == "off" else key)
    elif action == "hide" and key in ("on", "off"):
        companions.set_hidden(session, owner, key == "on")
        applied = True
    elif action in ("look", "accessory"):
        applied = companions.set_look(session, owner, key, special=action == "look")
    else:
        applied = False
    if not applied:
        return None
    pet = companions.key_for(companions.equipment(session, owner).get("item_id"))
    return (
        views.pet_detail(session, owner, pet, lang) if pet else views.pet_list(session, owner, lang)
    )


def _friend_action(
    session: Session, owner: int, who: str, action: Action, lang: str
) -> views.Panel | Replay | None:
    if who not in FRIENDS:
        return None
    if action.kind == "scene" and action.chapter is not None:
        return _friend_replay(session, owner, who, action.chapter, lang)
    if action.kind == "friend":
        return views.friend_detail(session, owner, who, lang)
    if action.kind == "title" and friendship.choose_title(session, owner, who):
        return Replay(i18n.t("social.friend.title_equipped", lang))
    path = (
        friendship.room_picture(session, owner, who, framed=True)
        if action.kind == "framed"
        else None
    )
    return Replay(i18n.t(f"social.friend.{who}.name", lang), path, framed=True) if path else None


def activate(
    session: Session, owner: int, action: Action, lang: str
) -> views.Panel | Replay | None:
    """Resolve a collection action and recheck all ownership and chapter requirements."""
    kind, key = action.kind, action.key
    if key is None or (action.chapter is not None and kind != "scene"):
        valid = key is None and kind in views.DESTINATIONS
        return collection_menu(session, owner, kind, lang) if valid else None
    if kind == "pet" and key in PETS:
        return views.pet_detail(session, owner, key, lang)
    if kind in ("play", "portrait") and key in PETS:
        return _pet_replay(session, owner, key, kind, lang)
    if kind in ("friend", "scene", "title", "framed"):
        return _friend_action(session, owner, key, action, lang)
    return _change(session, owner, kind, key, lang)
