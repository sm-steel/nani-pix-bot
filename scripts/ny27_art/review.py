"""Inspect generated PNGs and create local review sheets."""

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from .manifest import ImageJob

CANDIDATES = Path(".ny27-art/candidates")


def candidate_path(job: ImageJob) -> Path:
    """Give each request a local candidate file outside the source library."""
    return CANDIDATES / f"{job.key}.png"


def validated_png(job: ImageJob, data: bytes) -> Image.Image:
    """Validate a source PNG and return its reviewable RGBA image."""
    image, _ = prepare_png(job, data)
    return image


def prepare_png(job: ImageJob, data: bytes) -> tuple[Image.Image, bool]:
    """Validate the PNG and remove faint alpha noise if it reaches an edge."""
    expected = tuple(map(int, job.size.split("x")))
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if source.size != expected or getattr(source, "is_animated", False):
            raise ValueError(f"{job.key} requires one {job.size} PNG")
        image = source.convert("RGBA")
    alpha = image.getchannel("A")
    if _has_margin(job, alpha):
        return image, False
    clean = alpha.point(lambda value: value if value >= 16 else 0)
    if not _has_margin(job, clean):
        raise ValueError(f"{job.key} has artwork touching the canvas edge")
    image.putalpha(clean)
    return image, True


def _has_margin(job: ImageJob, alpha: Image.Image) -> bool:
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError(f"{job.key} has no visible subject")
    left, top, right, bottom = bounds
    return min(left, top, alpha.width - right, alpha.height - bottom) >= 1


def save_new(path: Path, data: bytes) -> None:
    """Write a candidate or approved asset without replacing an existing file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        target.write(data)


def contact_sheet(jobs: tuple[ImageJob, ...], root: Path) -> Image.Image:
    """Show each approved or pending asset on light and dark backgrounds."""
    columns = 4
    tile_width, tile_height = 200, 124
    rows = (len(jobs) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * tile_width, rows * tile_height), "#e8dcd4")
    for index, job in enumerate(jobs):
        x = index % columns * tile_width
        y = index // columns * tile_height
        _draw_job(sheet, job, root, (x, y))
    return sheet


def _draw_job(sheet: Image.Image, job: ImageJob, root: Path, origin: tuple[int, int]) -> None:
    x, y = origin
    approved, candidate = root / job.output, root / candidate_path(job)
    path = approved if approved.is_file() else candidate
    status = _status(approved, candidate)
    ImageDraw.Draw(sheet).text((x + 4, y + 4), f"{job.key}\n{status}", fill="#201930")
    if path.is_file():
        with Image.open(path) as source:
            image = source.convert("RGBA")
        image.thumbnail((96, 88), Image.Resampling.LANCZOS)
        _preview(sheet, image, (x + 2, y + 34), "#fff5e4")
        _preview(sheet, image, (x + 100, y + 34), "#22203f")


def _status(approved: Path, candidate: Path) -> str:
    if approved.is_file():
        return "approved"
    if candidate.is_file():
        return "candidate"
    return "missing"


def _preview(sheet: Image.Image, image: Image.Image, origin: tuple[int, int], color: str) -> None:
    tile = Image.new("RGBA", (96, 88), color)
    tile.alpha_composite(image, ((96 - image.width) // 2, (88 - image.height) // 2))
    sheet.paste(tile, origin)
