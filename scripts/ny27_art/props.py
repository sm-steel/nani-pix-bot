"""Resolve #533 art briefs into the shared New Year ImageJob contract."""

from pathlib import Path

from scripts.ny27_art.companions import ACCESSORY_PIVOT, RUNTIME_SIZE, SOURCE
from scripts.ny27_art.manifest import CLUB, NANI, ImageJob

from scripts.ny27_art.props_briefs import (
    BOND,
    BOND_TROPHIES,
    BORDERS,
    EMBLEMS,
    GIFTS,
    SHOP,
    TROPHIES,
    UNIVERSAL,
)

RUNTIME = Path("src/nani_pix_bot/assets/seasons/newyear_1")
PETS = tuple(SHOP)
_REQUEST_SIZE = "1024x1024"
_STYLE = (
    "Original illustrated collectible for a winter anime club. Clean cel-shaded edges and "
    "strong contours. Use amber, indigo, peach and cool CRT accents. Make it readable at "
    "phone size. True transparent background, generous padding, no lettering or numerals."
)
_EMBLEM = "Make one compact stand-alone motif with no medallion or background."
_BORDER = "Make a centered empty circular tier rim, transparent inside and outside."
_TROPHY = "Make one three-quarter-view cabinet collectible, with clean display silhouette."
_GIFT = "Make one self-contained prize illustration with a readable silhouette and no scenery."
_POSTCARD = (
    "Frame the indicated character and writing scene inside one rectangular postcard. "
    "Preserve the appearance in the attached canon. Leave the wish area blank."
)


def _job(
    key: str, brief: str, direction: str, references: tuple[Path, ...] = (), size: int = 384
) -> ImageJob:
    return ImageJob(
        key,
        RUNTIME / f"{key}.png",
        f"{_STYLE} {direction} {brief}",
        _REQUEST_SIZE,
        references,
        runtime_size=size,
    )


def _masters(*pets: str) -> tuple[Path, ...]:
    return tuple(SOURCE / pet / "master.png" for pet in pets)


def _gift_job(key: str, brief: str) -> ImageJob:
    if key.endswith("_postcard"):
        speaker = key.removesuffix("_postcard")
        references = NANI if speaker == "nani" else (CLUB / speaker / "master.png",)
        return _job(f"gifts/{key}", brief, _POSTCARD, references, RUNTIME_SIZE)
    return _job(f"gifts/{key}", brief, _GIFT)


def accessory_targets() -> dict[str, tuple[str, ...]]:
    """Map accessory art keys to the companions eligible to wear the sprite."""
    return {
        **{f"gifts/{key}": PETS for key in UNIVERSAL},
        **{
            f"companions/accessories/{key}": (pet,)
            for collection in (SHOP, BOND)
            for pet, (key, _) in collection.items()
        },
    }


def prop_outputs(job: ImageJob) -> tuple[Path, ...]:
    """Include the equipment lookup for each universal gift overlay."""
    reward = job.output.stem
    if job.key == f"gifts/{reward}" and reward in UNIVERSAL:
        return (
            job.output,
            RUNTIME / "companions/accessories" / job.output.name,
            *accessory_variants(job),
        )
    return (job.output,)


def accessory_variants(job: ImageJob) -> dict[Path, str]:
    """Map each universal accessory variant to its fitted companion."""
    if job.key != f"gifts/{job.output.stem}" or job.output.stem not in UNIVERSAL:
        return {}
    return {RUNTIME / "companions" / pet / "accessories" / job.output.name: pet for pet in PETS}


def _accessory(key: str, brief: str, pets: tuple[str, ...]) -> ImageJob:
    return ImageJob(
        key,
        RUNTIME / f"{key}.png",
        f"{_STYLE} Draw only the accessory as a front overlay in the same three-quarter "
        "orientation as the attached companion references. In the 1024 px source, design "
        "it relative to the implied midpoint of the head crown at (512, 384). Keep that "
        "point fixed for every eligible anatomy including ears, horns and earless shapes. "
        "Position the wearable at its natural height relative to that point. Do not draw "
        f"the animal, an attachment guide, anchor mark or mannequin. {brief}",
        _REQUEST_SIZE,
        _masters(*pets),
        runtime_size=RUNTIME_SIZE,
        accessory_pivot=ACCESSORY_PIVOT,
    )


def props_jobs() -> tuple[ImageJob, ...]:
    """List each stable runtime asset and its source brief and references."""
    accessories = {
        **{f"gifts/{key}": brief for key, brief in UNIVERSAL.items()},
        **{
            f"companions/accessories/{key}": brief
            for collection in (SHOP, BOND)
            for key, brief in collection.values()
        },
    }
    return (
        *(_job(f"achievements/{key}", brief, _EMBLEM, size=256) for key, brief in EMBLEMS.items()),
        *(
            _job(f"achievements/borders/{key}", brief, _BORDER, size=256)
            for key, brief in BORDERS.items()
        ),
        *(_job(f"trophies/{key}", brief, _TROPHY) for key, brief in TROPHIES.items()),
        *(
            _job(f"trophies/bond_{pet}", brief, _TROPHY, _masters(pet))
            for pet, brief in BOND_TROPHIES.items()
        ),
        *(_gift_job(key, brief) for key, brief in GIFTS.items()),
        *(_accessory(key, accessories[key], pets) for key, pets in accessory_targets().items()),
    )


def object_groups() -> dict[str, tuple[ImageJob, ...]]:
    """Group reference-free artwork for sprite sheet requests."""
    groups = {"emblems": [], "borders": [], "trophies": [], "gifts": []}
    for job in props_jobs():
        if job.references:
            continue
        category = job.key.split("/")[0]
        if category == "achievements":
            category = "borders" if "/borders/" in job.key else "emblems"
        groups[category].append(job)
    return {key: tuple(jobs) for key, jobs in groups.items()}


def object_batches() -> dict[str, tuple[ImageJob, ...]]:
    """Allocate row-major cells with matching art scales within sheets."""
    batches = {}
    for category, group in object_groups().items():
        capacity = 16 if category == "emblems" else 6
        for offset in range(0, len(group), capacity):
            batches[f"{category}-{offset // capacity + 1}"] = group[offset : offset + capacity]
    return batches
