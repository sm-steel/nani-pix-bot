"""Load the upload manifest and assemble reference-bound generation jobs."""

import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "assets/mascot/stickers/ny27"
PACK = "nani_pix_by_nani_pix_bot"
MODEL = "gpt-image-2.6-sunburst"
NUMBERS = range(1, 25)
FILES = tuple(f"stickers/{number:02}.webp" for number in NUMBERS)
MASTERS = Path("assets/mascot")
NANI_REFERENCES = [MASTERS / "main_reference.png", MASTERS / "reference_sheet.png"]
FRIENDS = ("hina", "rei", "souta")
PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")


class Sticker(TypedDict):
    """One sticker in owner upload order."""

    file: str
    category: Literal["seasonal", "evergreen"]
    title: str
    emoji: str
    cast: list[str]
    scene: str
    pet: NotRequired[str]


class ImageJob(TypedDict):
    """The output, reference attachments and prompt for one API request."""

    file: str
    references: list[str]
    prompt: str


class JobManifest(TypedDict):
    """The selected jobs and the pinned image generation model."""

    model: str
    jobs: list[ImageJob]


def load_manifest() -> list[Sticker]:
    """Read the fixed production manifest shipped with the tools."""
    data = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    stickers: list[Sticker] = data["stickers"]
    if data["pack"] != PACK or data["model"] != MODEL:
        raise ValueError("manifest pack or image model is invalid")
    if tuple(sticker["file"] for sticker in stickers) != FILES:
        raise ValueError("manifest must list stickers 01 through 24 in upload order")
    categories = ["seasonal"] * 12 + ["evergreen"] * 12
    if [sticker["category"] for sticker in stickers] != categories:
        raise ValueError("manifest must list 12 seasonal then 12 evergreen stickers")
    for sticker in stickers:
        cast = sticker["cast"]
        if not cast or set(cast) - {"nani", *FRIENDS}:
            raise ValueError(f"{sticker['file']} has an invalid cast")
        if sticker.get("pet") and sticker["pet"] not in PETS:
            raise ValueError(f"{sticker['file']} has an invalid companion")
    return stickers


def references(sticker: Sticker) -> list[Path]:
    """Resolve the canonical references required by a single scene."""
    cast = sticker["cast"]
    paths = list(NANI_REFERENCES) if "nani" in cast else []
    paths.extend(MASTERS / "club" / friend / "master.png" for friend in FRIENDS if friend in cast)
    if len(cast) > 1:
        paths.append(MASTERS / "club/lineup.png")
    if pet := sticker.get("pet"):
        paths.append(MASTERS / "companions" / pet / "master.png")
    return paths


def generation_jobs(stickers: list[Sticker], root: Path = ROOT) -> JobManifest:
    """Build the offline API job manifest once all canonical masters exist."""
    missing = {
        path.as_posix()
        for sticker in stickers
        for path in references(sticker)
        if not (root / path).is_file()
    }
    if missing:
        raise ValueError(f"canonical references are missing: {', '.join(sorted(missing))}")
    base = (SOURCE / "prompt.txt").read_text(encoding="utf-8").strip()
    return {
        "model": MODEL,
        "jobs": [
            {
                "file": Path(sticker["file"]).with_suffix(".png").name,
                "references": [path.as_posix() for path in references(sticker)],
                "prompt": f"{base}\n\nScene: {sticker['scene']}",
            }
            for sticker in stickers
        ],
    }
