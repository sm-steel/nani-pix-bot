"""Review and export New Year props without contacting the image service."""

import argparse
import json
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from scripts.ny27_art.companions import RUNTIME as COMPANIONS
from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.platform import image_fields
from scripts.ny27_art.props import (
    RUNTIME,
    accessory_targets,
    object_batches,
    prop_outputs,
    props_jobs,
)
from scripts.ny27_art.props_alpha import clear_alpha_noise
from scripts.ny27_art.props_sheets import persist_crops, sheet_request
from scripts.ny27_art.registration import export_png
from scripts.ny27_art.review import candidate_path, contact_sheet, save_new

_REVIEW = Path(".ny27-art") / "props-review"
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


def export_prop(job: ImageJob, data: bytes, anchor: tuple[int, int] | None = None) -> bytes:
    """Check source transparency, runtime padding and empty tier-border centers."""
    png = export_png(job, clear_alpha_noise(data), anchor)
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
        data = export_prop(job, (root / candidate_path(job)).read_bytes(), anchor)
        outputs.update((root / path, data) for path in prop_outputs(job))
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
    with Image.open(BytesIO(export_prop(job, data, anchor))) as source:
        accessory = source.copy()
    tile, label = 104, 22
    sheet = Image.new("RGB", ((len(_POSES) + 1) * tile, len(pets) * tile + label), "#fff5e4")
    draw = ImageDraw.Draw(sheet)
    for column, pose in enumerate(_POSES, 1):
        draw.text((column * tile + 4, 4), pose, fill="#291b39")
    for row, pet in enumerate(pets):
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
        (image.width // 2, image.height // 2), text, fill="#282035", font=font, anchor="mm"
    )
    return image


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="Print all source and sheet requests.")
    crop = commands.add_parser("crop", help="Validate and stage all crops from a source sheet.")
    crop.add_argument("batch", choices=object_batches())
    crop.add_argument("source", type=Path)
    for command in ("review", "approve", "fit"):
        child = commands.add_parser(command)
        child.add_argument("selection")
        if command in {"approve", "fit"}:
            child.add_argument("--anchor", type=int, nargs=2, metavar=("X", "Y"))
    ornament = commands.add_parser("ornament")
    ornament.add_argument("serial", type=int)
    return parser.parse_args()


def _selection(name: str) -> tuple[ImageJob, ...]:
    batch = object_batches().get(name)
    if batch is not None:
        return batch
    for job in props_jobs():
        if job.key == name:
            return (job,)
    raise ValueError(f"{name} is not a prop key or batch")


def _save_review(root: Path, name: str, image: Image.Image) -> None:
    path = root / _REVIEW / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    print(path.relative_to(root).as_posix())


def _fit(root: Path, selection: str, anchor: tuple[int, int] | None) -> None:
    if selection not in accessory_targets():
        raise ValueError(f"{selection} is not an accessory key")
    job = _selection(selection)[0]
    data = (root / candidate_path(job)).read_bytes()
    _save_review(root, f"fit/{selection}", accessory_contact(root, job, data, anchor))


def main() -> None:
    """Run a prop manifest, validation or export command from the project root."""
    args = _parse()
    root = Path.cwd()
    anchor = None if getattr(args, "anchor", None) is None else (args.anchor[0], args.anchor[1])
    match args.command:
        case "manifest":
            print(json.dumps(request_manifest(), indent=2))
        case "crop":
            persist_crops(root, args.batch, args.source.read_bytes())
        case "review":
            _save_review(root, args.selection, contact_sheet(_selection(args.selection), root))
        case "approve":
            export_approved(root, _selection(args.selection), anchor)
        case "fit":
            _fit(root, args.selection, anchor)
        case "ornament":
            _save_review(root, f"ornament-{args.serial}", numbered_ornament(root, args.serial))


if __name__ == "__main__":
    main()
