"""Publish furnished-room, clubroom, and ending-card previews for the guide."""

import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from nani_pix_bot.services import i18n
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR
from nani_pix_bot.services.rooms.catalogue import FURNITURE, RUN_ID, Slot
from nani_pix_bot.services.rooms.clubroom import (
    FINALE_DAY,
    ClubroomProgress,
    ParticipantPet,
    clubroom_scene,
)
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT
from nani_pix_bot.services.rooms.render import PetArt, clubroom_image, load_asset, room_image
from nani_pix_bot.services.seasons.ending_album import ALBUM

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs/site/src/assets/generated"
ALBUM_DESCRIPTIONS = ROOT / "docs/site/src/newyear-album-descriptions.json"
LANGS = ("en", "ru")
_FURNISHINGS = {
    Slot.WALLPAPER: "indigo",
    Slot.FLOOR: "tatami",
    Slot.TABLE: "kotatsu",
    Slot.SEATING: "sofa",
    Slot.SCREEN: "projector",
    Slot.SHELF: "manga",
    Slot.LIGHT: "stars",
    Slot.SEASONAL_PROP: "mandarin_bowl",
}


def _required_art(key: str) -> Image.Image:
    art = load_asset(key)
    if art is None:
        raise FileNotFoundError(f"missing guide room art {key}")
    return art


def _furnished_preview() -> bytes:
    furniture = {
        item.slot: item.item_id
        for item in FURNITURE.values()
        if _FURNISHINGS.get(item.slot) == item.key
    }
    poster = ALBUM[0].cards[0]
    trophy = "golden_remote"
    layout = {
        **DEFAULT_LAYOUT,
        **furniture,
        Slot.POSTER_1: poster.item_key,
        Slot.TROPHY_1: trophy,
    }
    display = {poster.item_key: poster.asset, trophy: "trophies/golden_remote.png"}
    return room_image(layout, display, PetArt("companions/mochi/sleeping.png"), _required_art)


def room_previews() -> dict[str, bytes]:
    """Render two personal rooms and two early clubroom stages with runtime compositing."""
    pets = (
        ParticipantPet(1, "mochi", "companions/mochi/happy.png"),
        ParticipantPet(2, "mikan", "companions/mikan/happy.png"),
    )
    opening = clubroom_scene(ClubroomProgress(0), FINALE_DAY)
    later = clubroom_scene(ClubroomProgress(40, pets), FINALE_DAY)
    return {
        "newyear-room-starter.webp": room_image(DEFAULT_LAYOUT, {}, None, _required_art),
        "newyear-room-furnished.webp": _furnished_preview(),
        "newyear-clubroom-opening.webp": clubroom_image(opening, 0, _required_art),
        "newyear-clubroom-glitch.webp": clubroom_image(later, 0, _required_art),
    }


def _thumbnail(image: Image.Image, target: Path, size: tuple[int, int]) -> None:
    image.thumbnail(size, Image.Resampling.LANCZOS)
    image.save(target, "WEBP", quality=85)


def _names(key: str) -> dict[str, str]:
    return {lang: i18n.t(key, lang) for lang in LANGS}


def _album_gallery(out_dir: Path) -> None:
    descriptions = json.loads(ALBUM_DESCRIPTIONS.read_text(encoding="utf-8"))
    sets = []
    for group in ALBUM:
        cards = []
        for card in group.cards:
            name = f"newyear-card-{card.number:02}.webp"
            with Image.open(SEASON_ART_DIR / RUN_ID / card.asset) as image:
                _thumbnail(image, out_dir / name, (480, 270))
            cards.append(
                {
                    "image": name,
                    "title": _names(f"album.card.{card.number}"),
                    "description": descriptions[f"{card.number:02}"],
                }
            )
        sets.append({"title": _names(f"album.set.{group.key}"), "cards": cards})
    (out_dir / "newyear-album.json").write_text(
        json.dumps(sets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def generate(out_dir: Path) -> None:
    """Write reusable room images, album thumbnails and the localized gallery index."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, png in room_previews().items():
        with Image.open(BytesIO(png)) as image:
            _thumbnail(image, out_dir / name, (1200, 675))
    _album_gallery(out_dir)


if __name__ == "__main__":
    generate(OUT_DIR)
