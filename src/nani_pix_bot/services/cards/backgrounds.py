"""Optional anime-styled card backgrounds (spec §7): image files the operator
drops into `assets/backgrounds/<slot>/`. Pure file lookup, no Telegram."""

from contextlib import suppress
from pathlib import Path

from nani_pix_bot.models.enums import OutboxKind, Rarity
from nani_pix_bot.seasons.newyear_glitches import RUN_ID as NEWYEAR_RUN_ID

BACKGROUND_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "backgrounds"
_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
SEASON_ART_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "seasons"
_NEWYEAR_ANNOUNCEMENT_ART = {
    OutboxKind.SEASON_TEASER: "teaser.jpg",
    OutboxKind.SEASON_START: "key_visual.jpg",
    OutboxKind.SEASON_END: "finale.jpg",
}


def unlock_slot(rarity: Rarity) -> str:
    return f"unlock/{rarity.value}"


def podium_slot(period_type: str) -> str:
    return f"podium/{period_type}"


def load_background(slot: str, seed: int) -> bytes | None:
    """The bytes of one image of the slot, picked by `seed` among the files
    sorted by name (so a player always gets the same one); None if none."""
    folder = BACKGROUND_DIR / slot
    if not folder.is_dir():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in _SUFFIXES)
    if not files:
        return None
    return files[seed % len(files)].read_bytes()


def season_stamp(run_id: str, *, plus: bool) -> bytes | None:
    """The run's season-stamp art (`stamp_plus.png` for the Sakura+ gold one,
    else `stamp.png`), or None before the art lands."""
    path = SEASON_ART_DIR / run_id / ("stamp_plus.png" if plus else "stamp.png")
    return path.read_bytes() if path.is_file() else None


def season_background(run_id: str, *, announcement: OutboxKind | None = None) -> bytes | None:
    """Prefer New Year announcement art when available, then the run's key visual."""
    folder = SEASON_ART_DIR / run_id
    if (
        run_id == NEWYEAR_RUN_ID
        and announcement is not None
        and (filename := _NEWYEAR_ANNOUNCEMENT_ART.get(announcement))
    ):
        with suppress(OSError):
            return (folder / filename).read_bytes()
    for suffix in sorted(_SUFFIXES):
        path = folder / f"key_visual{suffix}"
        if path.is_file():
            return path.read_bytes()
    return None
