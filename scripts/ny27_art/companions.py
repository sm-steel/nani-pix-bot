"""Resolve the companion manifest into source and runtime art requests."""

from pathlib import Path

from .manifest import MASCOT, ImageJob, load_prompts

SOURCE = MASCOT / "companions"
RUNTIME = Path("src/nani_pix_bot/assets/seasons/newyear_1/companions")
RUNTIME_SIZE = 512
ACCESSORY_PIVOT = (256, 192)
_REQUEST_SIZE = "1024x1024"


def companion_jobs() -> tuple[ImageJob, ...]:
    """List six canonical masters followed by ten derivatives per companion."""
    data = load_prompts(SOURCE / "prompts.json")
    subjects = data["companions"]
    masters = tuple(_master(data, key, spec) for key, spec in subjects.items())
    derivatives = tuple(
        _derivative(data, key, spec, pose)
        for key, spec in subjects.items()
        for pose in (*data["poses"], "portrait")
    )
    return (*masters, *derivatives)


def _master(data: dict, key: str, spec: dict) -> ImageJob:
    return ImageJob(
        f"companions/{key}/master",
        SOURCE / key / "master.png",
        f"{data['style']} {spec['name']}. {spec['appearance']} {data['master']}",
        _REQUEST_SIZE,
    )


def _derivative(data: dict, key: str, spec: dict, pose: str) -> ImageJob:
    if pose == "portrait":
        direction = data["portrait"]
        pivot = None
    else:
        action = data["poses"][pose].format(special=spec["special"], bond=spec["bond"])
        direction = f"{data['registered']} {action}"
        pivot = ACCESSORY_PIVOT
    return ImageJob(
        f"companions/{key}/{pose}",
        RUNTIME / key / f"{pose}.png",
        f"{data['style']} {spec['name']}. {spec['appearance']} {direction}",
        _REQUEST_SIZE,
        (SOURCE / key / "master.png",),
        runtime_size=RUNTIME_SIZE,
        accessory_pivot=pivot,
    )
