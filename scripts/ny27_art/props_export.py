"""Review and export New Year props without contacting the image service."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from scripts.ny27_art.companions import RUNTIME as COMPANIONS
from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.platform import image_fields
from scripts.ny27_art.props import (
    RUNTIME,
    accessory_targets,
    accessory_variants,
    object_batches,
    prop_outputs,
    props_jobs,
)
from scripts.ny27_art.props_alpha import clear_alpha_noise
from scripts.ny27_art.props_placement import register_accessory
from scripts.ny27_art.props_sheets import sheet_request
from scripts.ny27_art.registration import export_png
from scripts.ny27_art.review import candidate_path, save_new

_POSES = (
    "idle",
    "happy",
    "sleeping",
    "excited",
    "confused",
    "sad",
    "celebrating",
    "special",
    "bond",
)
_FONT = Path("src/nani_pix_bot/assets/fonts/NotoSans-Bold.ttf")


def request_manifest() -> list[dict]:
    """Describe the exact request fields, dependencies and runtime outputs."""
    entries = [_entry(job) for job in props_jobs()]
    for batch, members in object_batches().items():
        entries.append(_entry(sheet_request(batch), [job.key for job in members]))
    return entries


def _entry(job: ImageJob, members: list[str] | None = None) -> dict:
    entry = {
        "key": job.key,
        "output": job.output.as_posix(),
        "references": [path.as_posix() for path in job.references],
        "runtime_size": job.runtime_size,
        "accessory_pivot": job.accessory_pivot,
        **image_fields(job),
    }
    if members is not None:
        entry["cells"] = members
    elif len(outputs := prop_outputs(job)) > 1:
        entry["runtime_aliases"] = [path.as_posix() for path in outputs[1:]]
    return entry


def export_prop(
    job: ImageJob, data: bytes, anchor: tuple[int, int] | None = None, *, pet: str | None = None
) -> bytes:
    """Check source transparency, runtime padding and empty tier-border centers."""
    data = clear_alpha_noise(data)
    if job.accessory_pivot is not None and anchor is None:
        targets = accessory_targets()[job.key]
        index = 0 if pet is None else targets.index(pet)
        data, anchor = register_accessory(job, data, index)
    png = export_png(job, data, anchor)
    with Image.open(BytesIO(png)) as image:
        alpha = image.getchannel("A")
        width, height = image.size
        bounds = alpha.point([0] * 16 + [255] * 240).getbbox()
        if bounds is None:
            raise ValueError(f"{job.key} has no visible subject at runtime size")
        left, top, right, bottom = bounds
        dimensions = right - left, bottom - top
        if max(dimensions) < width // 16 or min(dimensions) < width // 32:
            raise ValueError(f"{job.key} subject is too small at runtime size")
        if min(left, top, width - right, height - bottom) < 1:
            raise ValueError(f"{job.key} artwork touches the runtime edge")
        if "/borders/" in job.key:
            center = alpha.crop(
                (width * 5 // 16, height * 5 // 16, width * 11 // 16, height * 11 // 16)
            )
            if center.getbbox() is not None:
                raise ValueError(f"{job.key} tier border center is not transparent")
    return png


def export_approved(
    root: Path, jobs: tuple[ImageJob, ...], anchor: tuple[int, int] | None = None
) -> None:
    """Preflight all reviewed candidates before exporting immutable runtime files."""
    outputs = {}
    for job in jobs:
        data = (root / candidate_path(job)).read_bytes()
        variants = accessory_variants(job)
        default = export_prop(job, data, anchor)
        for path in prop_outputs(job):
            pet = variants.get(path)
            outputs[root / path] = (
                default if pet is None else export_prop(job, data, anchor, pet=pet)
            )
        if variants and anchor is None:
            preview = replace(job, accessory_pivot=None)
            outputs[root / job.output] = export_prop(preview, data)
    for path, data in outputs.items():
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"{path.name} already has a different runtime image")
    for path, data in outputs.items():
        if not path.exists():
            save_new(path, data)


def _sprite(path: Path, size: tuple[int, int]) -> Image.Image:
    with Image.open(path, formats=["PNG"]) as source:
        if source.size != size or source.mode != "RGBA" or getattr(source, "is_animated", False):
            raise ValueError(f"{path.name} has an invalid overlay canvas")
        return source.copy()


def accessory_contact(
    root: Path, job: ImageJob, data: bytes, anchor: tuple[int, int] | None
) -> Image.Image:
    """Preview a registered overlay at phone scale on every eligible pet and pose."""
    pets = accessory_targets()[job.key]
    tile, label = 104, 22
    sheet = Image.new("RGB", ((len(_POSES) + 1) * tile, len(pets) * tile + label), "#fff5e4")
    draw = ImageDraw.Draw(sheet)
    for column, pose in enumerate(_POSES, 1):
        draw.text((column * tile + 4, 4), pose, fill="#291b39")
    for row, pet in enumerate(pets):
        with Image.open(BytesIO(export_prop(job, data, anchor, pet=pet))) as source:
            accessory = source.copy()
        y = row * tile + label
        draw.text((4, y + 34), pet, fill="#291b39")
        for column, pose in enumerate(_POSES, 1):
            target = root / COMPANIONS / pet / f"{pose}.png"
            _paste_overlay(sheet, target, accessory, (column * tile, y))
    return sheet


def _paste_overlay(
    sheet: Image.Image,
    target: Path,
    accessory: Image.Image,
    origin: tuple[int, int],
) -> None:
    art = _sprite(target, accessory.size)
    art.alpha_composite(accessory)
    sprite = art.resize((48, 48), Image.Resampling.LANCZOS)
    for x, color in ((0, "#fff5e4"), (50, "#22203f")):
        tile = Image.new("RGBA", (50, 100), color)
        tile.alpha_composite(sprite, (1, 26))
        sheet.paste(tile, (origin[0] + x, origin[1]))


def numbered_ornament(root: Path, serial: int) -> Image.Image:
    """Apply the saved souvenir serial to its blank center band."""
    if serial < 1:
        raise ValueError("ornament serial must be positive")
    path = root / RUNTIME / "gifts/ornament.png"
    with Image.open(path, formats=["PNG"]) as source:
        image = source.convert("RGBA")
    size = image.width // 12
    font = ImageFont.truetype(root / _FONT, size)
    text = str(serial)
    if font.getlength(text) > image.width // 3:
        size = max(1, int(size * (image.width // 3) / font.getlength(text)))
        font = ImageFont.truetype(root / _FONT, size)
    ImageDraw.Draw(image).text(
        (image.width // 2, image.height * 7 // 12), text, fill="#282035", font=font, anchor="mm"
    )
    return image


if __name__ == "__main__":
    from scripts.ny27_art.props_cli import main

    main()
