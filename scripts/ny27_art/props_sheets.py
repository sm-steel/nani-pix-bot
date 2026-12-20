"""Prepare and validate the New Year prop sprite sheets."""

from io import BytesIO
from pathlib import Path

from PIL import Image

from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.props import object_batches
from scripts.ny27_art.props_alpha import clear_alpha_noise
from scripts.ny27_art.review import CANDIDATES, validated_png


def sheet_request(batch: str) -> ImageJob:
    """Describe the exact cell layout of a reference-free sprite sheet."""
    assets = object_batches()[batch]
    columns, rows, cell = _geometry(batch)
    prompts = [
        f"Row {index // columns + 1} column {index % columns + 1}: {job.prompt}"
        for index, job in enumerate(assets)
    ]
    return ImageJob(
        f"props-sheets/{batch}",
        CANDIDATES / f"props-sheets/{batch}.png",
        f"Transparent production sprite sheet, {columns} columns by {rows} rows, each cell "
        f"{cell} by {cell} pixels. Read cells left to right, then top to bottom. Draw exactly "
        "one centered illustration in each specified cell. For each icon leave at least 12% "
        "transparent padding on all four sides. Leave unspecified cells entirely blank. "
        "No lines, guides, backgrounds, typography or artwork across cell boundaries. "
        + " ".join(prompts),
        f"{columns * cell}x{rows * cell}",
    )


def _geometry(batch: str) -> tuple[int, int, int]:
    return (4, 4, 256) if batch.startswith("emblems-") else (3, 2, 512)


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def _normalize(image: Image.Image, bounds: tuple[int, int, int, int], extent: int) -> bytes:
    source_size = 1024
    icon = image.crop(bounds)
    scale = extent / max(icon.size)
    size = tuple(round(dimension * scale) for dimension in icon.size)
    icon = icon.resize((size[0], size[1]), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (source_size, source_size))
    canvas.paste(icon, ((source_size - icon.width) // 2, (source_size - icon.height) // 2))
    return _png(canvas)


def _crop(image: Image.Image, key: str) -> bytes:
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError(f"{key} sprite cell is empty")
    left, top, right, bottom = bounds
    if min(left, top, image.width - right, image.height - bottom) < 4:
        raise ValueError(f"{key} sprite cell overlaps its gutter")
    if min(right - left, bottom - top) < image.width // 8:
        raise ValueError(f"{key} sprite is too small for its cell")
    extent = 768
    if key.startswith("achievements/"):
        extent = 896 if "/borders/" in key else 576
    return _normalize(image, bounds, extent)


def split_sheet(batch: str, data: bytes) -> dict[str, bytes]:
    """Validate all cells and return centered source PNGs keyed by runtime asset."""
    image = validated_png(sheet_request(batch), clear_alpha_noise(data))
    assets = object_batches()[batch]
    columns, rows, cell = _geometry(batch)
    candidates = {}
    for index in range(columns * rows):
        x, y = index % columns * cell, index // columns * cell
        tile = image.crop((x, y, x + cell, y + cell))
        if index < len(assets):
            key = assets[index].key
            candidates[key] = _crop(tile, key)
        elif tile.getchannel("A").getbbox() is not None:
            raise ValueError(f"{batch} has artwork in unused cell {index + 1}")
    return candidates


def persist_crops(root: Path, batch: str, data: bytes) -> None:
    """Stage reviewed-size source crops for the shared contact sheet workflow."""
    crops = split_sheet(batch, data)
    paths = {root / CANDIDATES / f"{key}.png": png for key, png in crops.items()}
    for path, png in paths.items():
        if path.exists() and path.read_bytes() != png:
            raise ValueError(f"{path.name} already has a different candidate")
    for path, png in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("xb") as target:
                target.write(png)
