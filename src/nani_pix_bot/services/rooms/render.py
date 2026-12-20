"""Compositing contract for registered room layers and movable display art."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from types import MappingProxyType

from loguru import logger
from PIL import Image, ImageOps

from nani_pix_bot.services.rooms.catalogue import FURNITURE, TRUE_ENDING_ART, Slot
from nani_pix_bot.services.rooms.clubroom import ClubroomScene

SIZE = (1600, 900)
Rect = tuple[int, int, int, int]
AssetLoader = Callable[[str], Image.Image | None]
ASSET_ROOT = Path(__file__).resolve().parents[2] / "assets"
_KEY = re.compile(r"[a-z0-9_-]+(?:/[a-z0-9_-]+)*\.(?:png|webp|jpg)")

ANCHORS = MappingProxyType(
    {
        Slot.POSTER_1: (215, 130, 245, 180),
        Slot.POSTER_2: (495, 130, 245, 180),
        Slot.PORTRAIT: (1155, 135, 205, 180),
        Slot.TROPHY_1: (1130, 365, 110, 125),
        Slot.TROPHY_2: (1280, 365, 110, 125),
        Slot.PET: (1130, 645, 290, 190),
    }
)
ROOM_LAYER_ORDER = (
    Slot.WALLPAPER,
    Slot.FLOOR,
    Slot.POSTER_1,
    Slot.POSTER_2,
    Slot.PORTRAIT,
    Slot.SHELF,
    Slot.TROPHY_1,
    Slot.TROPHY_2,
    Slot.DECORATION,
    Slot.SEASONAL_PROP,
    Slot.SCREEN,
    Slot.TABLE,
    Slot.SEATING,
    Slot.BED,
    Slot.PET,
    Slot.LIGHT,
)
CLUB_PET_ANCHORS = tuple(
    (220 + col * 295, 535 + row * 150, 260, 145) for row in range(2) for col in range(4)
)
CLUB_TROPHY_ANCHORS = (ANCHORS[Slot.TROPHY_1], ANCHORS[Slot.TROPHY_2])


@dataclass(frozen=True)
class PetArt:
    """Pet sprite and optional accessory registered to the pet's sprite canvas."""

    asset_key: str
    accessory_key: str | None = None


def load_asset(key: str) -> Image.Image | None:
    """Read packaged New Year or historical asset art by a safe relative key."""
    if _KEY.fullmatch(key) is None:
        logger.warning("ignored an invalid room asset key {asset_key!r}", asset_key=key)
        return None
    path = ASSET_ROOT / (key if key.startswith("seasons/") else f"seasons/newyear_1/{key}")
    try:
        with Image.open(path) as image:
            return image.convert("RGBA")
    except OSError:
        logger.warning("room asset {asset_key!r} is unavailable", asset_key=key)
        return None


def _registered(canvas: Image.Image, art: Image.Image, key: str) -> None:
    if art.size != SIZE:
        logger.warning("room asset {asset_key!r} has the wrong dimensions", asset_key=key)
        return
    canvas.alpha_composite(art.convert("RGBA"))


def _contained(canvas: Image.Image, art: Image.Image, rect: Rect, *, bottom: bool) -> None:
    x, y, width, height = rect
    scale = min(width / art.width, height / art.height)
    size = (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
    fitted = art.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    offset_y = height - fitted.height
    canvas.alpha_composite(
        fitted, (x + (width - fitted.width) // 2, y + (offset_y if bottom else offset_y // 2))
    )


def _placement(
    canvas: Image.Image, load: AssetLoader, key: str | None, anchor: Rect | None
) -> None:
    if key is None or (asset := load(key)) is None:
        return
    if anchor is None:
        _registered(canvas, asset, key)
    else:
        if key == TRUE_ENDING_ART:
            border = max(1, min(asset.size) // 24)
            asset = ImageOps.expand(asset.convert("RGBA"), border, "#c18a51")
        _contained(canvas, asset, anchor, bottom=False)


def _draw_pet(canvas: Image.Image, pet: PetArt, anchor: Rect, load: AssetLoader) -> None:
    art = load(pet.asset_key)
    if art is None:
        return
    art = art.convert("RGBA")
    if pet.accessory_key is not None and (accessory := load(pet.accessory_key)) is not None:
        layer = accessory.convert("RGBA").resize(art.size, Image.Resampling.LANCZOS)
        art.alpha_composite(layer)
    if (bounds := art.getbbox()) is not None:
        _contained(canvas, art.crop(bounds), anchor, bottom=True)


def _png(canvas: Image.Image) -> bytes:
    output = BytesIO()
    canvas.convert("RGB").save(output, "PNG", compress_level=1)
    return output.getvalue()


def _canvas() -> Image.Image:
    return Image.new("RGBA", SIZE, "#282943")


def room_image(
    layout: Mapping[Slot, str],
    display_assets: Mapping[str, str],
    pet: PetArt | None,
    load: AssetLoader = load_asset,
) -> bytes:
    """Render a fresh personal room in perspective order as PNG."""
    canvas = _canvas()
    for slot in ROOM_LAYER_ORDER:
        if slot == Slot.PET and pet is not None:
            _draw_pet(canvas, pet, ANCHORS[slot], load)
        elif (item_id := layout.get(slot)) is not None:
            item = FURNITURE.get(item_id)
            key = item.asset_key if item is not None else display_assets.get(item_id)
            _placement(canvas, load, key, ANCHORS.get(slot))
    return _png(canvas)


def clubroom_image(scene: ClubroomScene, page: int, load: AssetLoader = load_asset) -> bytes:
    """Render a clubroom stage with its baked-in cast, trophies and one pet page."""
    canvas = _canvas()
    _placement(canvas, load, scene.background_key, None)
    for key, anchor in zip(scene.trophy_keys, CLUB_TROPHY_ANCHORS, strict=False):
        _placement(canvas, load, key, anchor)
    for pet, anchor in zip(scene.page(page), CLUB_PET_ANCHORS, strict=False):
        _draw_pet(canvas, PetArt(pet.asset_key, pet.accessory_key), anchor, load)
    return _png(canvas)
