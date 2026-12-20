"""Resolve the immutable item choices stored for finale postcard replay."""

import re
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from nani_pix_bot.models.enums import CosmeticSlot
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import i18n, mascot
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR, season_stamp
from nani_pix_bot.services.cards.finale_postcard import (
    ClubFriend,
    PostcardArt,
    PostcardSnapshot,
    compose_postcard,
)
from nani_pix_bot.services.cosmetics.frames import apply_frame
from nani_pix_bot.services.cosmetics.looks import banner_path
from nani_pix_bot.services.seasons.finale import RUN_ID

_SLUG = re.compile(r"[a-z0-9_]+")
_VISUAL = re.compile(r"(?:[a-z0-9_]+/)+[a-z0-9_]+\.(?:png|webp|jpg)")
_ART = SEASON_ART_DIR / RUN_ID
_SOCIAL = "nani_pix_bot.services.ny27_social"


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _companion(selection: dict[str, Any]) -> bytes | None:
    item = selection.get("item_id") or ""
    key = item.removeprefix(f"{RUN_ID}/companion.")
    if not key or not _SLUG.fullmatch(key) or selection.get("hidden", False):
        return None
    accessory = selection.get("accessory") or ""
    if find_spec(_SOCIAL) is None:
        return _read(_ART / "companions" / key / "idle.png")
    art = import_module(f"{_SOCIAL}.art")
    look = art.CompanionArt(
        key,
        art.Pose.IDLE,
        accessory if _SLUG.fullmatch(accessory) else None,
        appearance=bool(selection.get("special")),
    )
    sprite = art.sprite(look, (480, 480))
    return art.png(sprite) if sprite is not None else None


def _keepsake(item_id: str | None) -> bytes | None:
    if not item_id:
        return None
    resolved = registry.item(item_id)
    if resolved is not None and _VISUAL.fullmatch(resolved.item.look):
        return _read(_ART / resolved.item.look)
    kind, _, key = item_id.removeprefix(f"{RUN_ID}/").partition(".")
    if kind == "trophy" and _SLUG.fullmatch(key):
        return _read(_ART / "trophies" / f"{key}.png")
    return None


def _item(equipped: dict[str, str], slot: CosmeticSlot) -> registry.ResolvedItem | None:
    item_id = equipped.get(slot)
    return registry.item(item_id) if item_id is not None else None


def _art(data: dict[str, Any]) -> PostcardArt:
    equipped = data["equipped"]
    banner = _item(equipped, CosmeticSlot.PROFILE_BANNER)
    costume = _item(equipped, CosmeticSlot.MASCOT_COSTUME)
    plus = season_stamp(RUN_ID, plus=True) if data["seal_plus"] else None
    return PostcardArt(
        banner=_read(banner_path(banner.run.run_id, banner.item.look)) if banner else None,
        costume=_read(mascot.pose_path(mascot.Pose.WIN, costume.item.look)) if costume else None,
        companion=_companion(data["companion"]),
        keepsake=_keepsake(data["keepsake"]),
        seal=plus or season_stamp(RUN_ID, plus=False),
    )


def render_frozen_postcard(data: dict[str, Any], lang: str) -> tuple[bytes, str]:
    """Render a snapshot without reading current player or season progress."""
    snapshot = PostcardSnapshot(
        data["name"] or i18n.t("finale.member", lang),
        ClubFriend(data["friend"]) if data["friend"] is not None else None,
        data["played"],
        data["hosted"],
        data["won"],
    )
    photo, caption = compose_postcard(snapshot, _art(data), lang)
    frame = _item(data["equipped"], CosmeticSlot.HOST_FRAME)
    return (apply_frame(photo, frame.item.look) if frame else photo), caption
