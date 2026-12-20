"""Friendship scores, scene access and room picture grants."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.services import i18n
from nani_pix_bot.services.achievements import titles
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.ny27_social import state
from nani_pix_bot.services.ny27_social.catalogue import ART, FRIENDS, FRIENDSHIP, level
from nani_pix_bot.services.ny27_social.state import Origin, item_id

_SCENE_ART = ("portrait", None, "vignette", "signed", "portrait")


@dataclass(frozen=True)
class Scene:
    """An unlocked scene and its optional illustration."""

    caption: str
    art: Path | None


def scores(session: Session, player_id: int) -> dict[str, int]:
    """Read each club member's permanent friendship score."""
    data = state.read(session, player_id, "friendship", "club")
    return {key: data.get(key, 0) for key in FRIENDS}


def _items(who: str, rank: int) -> list[str]:
    if rank == 4:
        return [item_id("portrait", f"friend_{who}_signed")]
    if rank == 5:
        return [
            item_id("portrait", f"friend_{who}"),
            item_id("portrait", f"friend_{who}_framed"),
            item_id("title", f"friend_{who}"),
        ]
    return []


def advance(
    session: Session, player_id: int, origin: Origin, base: int, preferred: set[str]
) -> tuple[tuple[str, int], ...]:
    """Apply new points and grant every crossed reward tier."""
    before = state.read(session, player_id, "friendship", "club", for_update=True)
    after = {key: before.get(key, 0) + base + 2 * (key in preferred) for key in FRIENDS}
    crossed = tuple(
        (key, rank)
        for key in FRIENDS
        for rank in range(
            level(before.get(key, 0), FRIENDSHIP) + 1, level(after[key], FRIENDSHIP) + 1
        )
    )
    state.store(session, player_id, "friendship", "club", after)
    state.grant(
        session,
        player_id,
        origin,
        [item for key, rank in crossed for item in _items(key, rank)],
        ItemSource.FRIENDSHIP,
    )
    return crossed


def _art(who: str, kind: str) -> Path:
    return ART / "friends" / who / f"{kind}.webp"


def scene(session: Session, player_id: int, who: str, chapter: int, lang: str) -> Scene | None:
    """Open or replay a scene only if the viewer has unlocked that chapter."""
    if who not in FRIENDS or not 1 <= chapter <= level(scores(session, player_id)[who], FRIENDSHIP):
        return None
    key = _SCENE_ART[chapter - 1]
    art = (
        room_picture(session, player_id, who, framed=False)
        if key == "signed"
        else (_art(who, key) if key else None)
    )
    return Scene(
        i18n.t(f"social.friend.{who}.scene{chapter}", lang),
        art,
    )


def room_picture(session: Session, player_id: int, who: str, *, framed: bool) -> Path | None:
    """Resolve an owned signed or framed friendship reward for a room slot."""
    kind = "framed" if framed else "signed"
    if who not in FRIENDS or not inventory.owns(
        session, player_id, item_id("portrait", f"friend_{who}_{kind}")
    ):
        return None
    return _art(who, "portrait" if framed else kind)


def choose_title(session: Session, player_id: int, who: str) -> bool:
    """Equip an unlocked Best Friend title using the profile's title field."""
    return who in FRIENDS and titles.choose_item(
        session, player_id, item_id("title", f"friend_{who}")
    )
