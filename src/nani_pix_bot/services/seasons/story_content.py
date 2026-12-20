"""Localized Marathon scenes and runtime media paths."""

from dataclasses import dataclass
from pathlib import Path

from nani_pix_bot.services.i18n import t

RUN_ID = "newyear_1"
ASSETS = Path(__file__).resolve().parents[2] / "assets" / "seasons" / RUN_ID
_CAST = (
    ("hina", "nani", "rei", "souta"),
    ("nani", "hina", "souta", "rei"),
    ("hina", "rei", "nani", "souta"),
    ("souta", "nani", "hina", "rei"),
    ("rei", "hina", "nani", "souta"),
    ("souta", "rei", "hina", "nani"),
    ("hina", "souta", "rei", "nani"),
    ("hina", "rei", "souta", "nani"),
    ("hina", "souta", "rei", "nani"),
)


@dataclass(frozen=True)
class Scene:
    """One chapter's localized title, dialogue and media key."""

    title: str
    lines: tuple[str, ...]
    asset: str


def scene(chapter: int, lang: str) -> Scene:
    """Render a chapter in the selected language."""
    key = f"marathon.chapter.{chapter}"
    lines = tuple(
        f"{t(f'newyear.cast.{speaker}', lang)} — {t(f'{key}.{line}', lang)}"
        for line, speaker in enumerate(_CAST[chapter - 1], 1)
    )
    return Scene(t(f"{key}.title", lang), lines, f"story/{chapter:02}.webp")
