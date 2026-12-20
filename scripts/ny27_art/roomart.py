"""Prepare requests and export reviewed art for personal rooms and the clubroom."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from .manifest import ROOT, ImageJob
from .platform import generate
from .review import candidate_path, save_new
from .roomart_manifest import (
    CANVAS,
    SHEETS,
    WALL_END,
    Box,
    furniture_bounds,
    request_manifest,
    room_jobs,
    room_path,
)
from .roomart_review import review_art


def _open_png(data: bytes, job: ImageJob) -> Image.Image:
    expected = tuple(map(int, job.size.split("x")))
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if source.size != expected or getattr(source, "is_animated", False):
            raise ValueError(f"{job.key} requires one {job.size} png")
        return source.convert("RGBA")


def _encode(image: Image.Image, format_name: str) -> bytes:
    stream = BytesIO()
    if format_name == "WEBP":
        image.convert("RGB").save(stream, format_name, quality=91, method=6)
    else:
        image.save(stream, format_name, optimize=True)
    return stream.getvalue()


def _solid_paint(image: Image.Image, key: str) -> Image.Image:
    if any(image.getchannel("A").histogram()[:192]):
        raise ValueError(f"{key} background must be opaque throughout the visible area")
    image.putalpha(255)
    return image


def _plate(source: Image.Image, job: ImageJob, floor_start: int | None) -> Image.Image:
    if floor_start is not None:
        return _registered_floor(source, job.key, floor_start)
    fitted = ImageOps.fit(source, CANVAS, Image.Resampling.LANCZOS)
    if job.key.startswith("clubroom/"):
        return _solid_paint(fitted, job.key)
    wall = job.key.startswith("rooms/wallpaper/")
    top, bottom = (0, WALL_END) if wall else (WALL_END, CANVAS[1])
    area = _solid_paint(fitted.crop((0, top, CANVAS[0], bottom)), job.key)
    layer = Image.new("RGBA", CANVAS)
    layer.paste(area, (0, top))
    return layer


def _registered_floor(source: Image.Image, key: str, top: int) -> Image.Image:
    if not key.startswith("rooms/floor/") or not 0 <= top < source.height:
        raise ValueError(f"{key} requires a floor crop within the source height")
    crop = source.crop((0, top, source.width, source.height))
    floor = _solid_paint(crop, key)
    region = floor.resize((CANVAS[0], CANVAS[1] - WALL_END), Image.Resampling.LANCZOS)
    layer = Image.new("RGBA", CANVAS)
    layer.paste(region, (0, WALL_END))
    return layer


def _cell_box(source: Image.Image, columns: int, index: int) -> Box:
    row, col = divmod(index, columns)
    width = source.width // columns
    height = source.height // 2
    return col * width, row * height, (col + 1) * width, (row + 1) * height


def _register(cell: Image.Image, box: Box, key: str) -> Image.Image:
    bounds = cell.getchannel("A").getbbox()
    if bounds is None:
        raise ValueError(f"{key} cell is empty")
    left, top, right, bottom = bounds
    if min(left, top, cell.width - right, cell.height - bottom) < 12:
        raise ValueError(f"{key} cell artwork touches the sheet gutter")
    left, top, right, bottom = box
    subject = ImageOps.contain(
        cell.crop(bounds), (right - left, bottom - top), Image.Resampling.LANCZOS
    )
    layer = Image.new("RGBA", CANVAS)
    layer.paste(subject, (left + (right - left - subject.width) // 2, bottom - subject.height))
    return layer


def _export_sheet(source: Image.Image, slot: str) -> dict[Path, bytes]:
    sheet = SHEETS[slot]
    source.putalpha(source.getchannel("A").point([0] * 16 + list(range(16, 256))))
    cells = [
        source.crop(_cell_box(source, sheet.columns, index)) for index in range(sheet.columns * 2)
    ]
    if any(cell.getchannel("A").getbbox() for cell in cells[len(sheet.pieces) :]):
        raise ValueError(f"{slot} sheet has artwork in an unused cell")
    return {
        room_path(slot, key): _encode(_register(cell, furniture_bounds(slot, key), key), "PNG")
        for key, cell in zip(sheet.pieces, cells, strict=False)
    }


def export_room(job: ImageJob, data: bytes, *, floor_start: int | None = None) -> dict[Path, bytes]:
    """Validate a reviewed source and encode its registered runtime files."""
    source = _open_png(data, job)
    if job.key.startswith("room-sheets/") and floor_start is None:
        return _export_sheet(source, job.key.split("/")[1])
    return {job.output: _encode(_plate(source, job, floor_start), job.output.suffix[1:].upper())}


def _write_exports(root: Path, outputs: dict[Path, bytes]) -> None:
    occupied = {path for path in outputs if (root / path).exists()}
    for path in occupied:
        if (root / path).read_bytes() != outputs[path]:
            raise ValueError(f"{path.as_posix()} already contains different artwork")
    for path in outputs.keys() - occupied:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temp:
            staged = Path(temp) / target.name
            save_new(staged, outputs[path])
            target.hardlink_to(staged)


def generate_candidate(job: ImageJob, root: Path) -> Path:
    """Request one missing candidate after checking its reference files."""
    candidate = candidate_path(job)
    if (root / candidate).is_file():
        return candidate
    for reference in job.references:
        if not (root / reference).is_file():
            raise ValueError(f"{job.key} requires {reference.as_posix()}")
    data = generate(job, root)
    _open_png(data, job)
    _write_exports(root, {candidate: data})
    return candidate


def _parse(jobs: dict[str, ImageJob]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="Print request inputs and expected outputs.")
    generation = commands.add_parser("generate", help="Request named candidates from Platform.")
    generation.add_argument("keys", choices=jobs, metavar="KEY", nargs="+")
    export = commands.add_parser("export", help="Export one reviewed PNG candidate.")
    export.add_argument("key", choices=jobs, metavar="KEY")
    export.add_argument("--source", type=Path, help="Read a PNG outside the candidate directory.")
    export.add_argument("--floor-start", type=int, help="Set the first source row of the flooring.")
    commands.add_parser("review", help="Validate the runtime pack and write contact sheets.")
    return parser.parse_args()


def main() -> int:
    """Run an offline manifest, export or runtime review command."""
    jobs = {job.key: job for job in room_jobs()}
    args = _parse(jobs)
    try:
        match args.command:
            case "manifest":
                print(json.dumps(request_manifest(tuple(jobs.values())), indent=2))
            case "generate":
                for key in args.keys:
                    path = generate_candidate(jobs[key], ROOT)
                    print(path.as_posix(), flush=True)
            case "export":
                job = jobs[args.key]
                candidate = args.source or ROOT / candidate_path(job)
                _write_exports(
                    ROOT, export_room(job, candidate.read_bytes(), floor_start=args.floor_start)
                )
            case "review":
                reviews = review_art(ROOT)
                _write_exports(
                    ROOT,
                    {
                        Path(".ny27-art") / f"room-{name}-contact.png": _encode(image, "PNG")
                        for name, image in reviews.items()
                    },
                )
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
