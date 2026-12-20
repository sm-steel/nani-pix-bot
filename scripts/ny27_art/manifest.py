"""Resolve the club prompt manifest into specific image requests."""

import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gpt-image-2.6-sunburst"
MASCOT = Path("assets/mascot")
CLUB = MASCOT / "club"
NANI = (MASCOT / "main_reference.png", MASCOT / "reference_sheet.png")


@dataclass(frozen=True)
class ImageJob:
    """One reviewable asset and its exact image request inputs."""

    key: str
    output: Path
    prompt: str
    size: str
    references: tuple[Path, ...] = ()
    runtime_size: int | None = None
    accessory_pivot: tuple[int, int] | None = None


def load_prompts(path: Path) -> dict:
    """Read the UTF-8 prompt data at a repository-relative path."""
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def club_jobs() -> tuple[ImageJob, ...]:
    """List club masters before the sheets that depend on them."""
    prompts = load_prompts(CLUB / "prompts.json")
    characters = prompts["characters"]
    masters = tuple(CLUB / key / "master.png" for key in characters)
    jobs = [
        _character_job(prompts, key, kind)
        for kind in ("master", "turnaround", "expressions", "palette")
        for key in characters
    ]
    identities = " ".join(
        f"{character['name']}. {character['appearance']}" for character in characters.values()
    )
    lineup = ImageJob(
        "club/lineup",
        CLUB / "lineup.png",
        f"{prompts['style']} {prompts['lineup']} {identities}",
        "1536x1024",
        (*NANI, *masters),
    )
    return (*jobs, lineup)


def _character_job(prompts: dict, key: str, kind: str) -> ImageJob:
    character = prompts["characters"][key]
    brief = prompts[kind].format(comedy=character["comedy"])
    references = () if kind == "master" else (CLUB / key / "master.png",)
    return ImageJob(
        f"club/{key}/{kind}",
        CLUB / key / f"{kind}.png",
        f"{prompts['style']} {character['name']}. {character['appearance']} {brief}",
        "1024x1536" if kind == "master" else "1536x1024",
        references,
    )
