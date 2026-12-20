"""Validate the runtime pack and compose room art contact sheets."""

from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw

from .roomart_manifest import (
    CANVAS,
    FURNITURE_ORDER,
    PLATES,
    RUNTIME,
    SHEETS,
    STAGES,
    WALL_END,
    club_path,
    furniture_bounds,
    room_jobs,
    room_path,
    runtime_paths,
)


def _runtime_image(root: Path, path: Path) -> Image.Image:
    name = path.suffix[1:].upper()
    with Image.open(root / path, formats=[name]) as source:
        mode = "RGB" if name == "WEBP" else "RGBA"
        if source.size != CANVAS or source.mode != mode or getattr(source, "is_animated", False):
            raise ValueError(f"{path.as_posix()} requires one 1600x900 {mode} {name.lower()}")
        return source.copy()


def _check_room_layer(slot: str, layer: Image.Image, key: str) -> None:
    alpha = layer.getchannel("A")
    if slot in PLATES:
        if alpha.tobytes() != _plate_mask(slot).tobytes():
            raise ValueError(f"{key} has a gap or overlap at the wall and floor join")
        return
    bounds = alpha.getbbox()
    left, top, right, bottom = furniture_bounds(slot, key)
    if bounds is None or not (
        left <= bounds[0] < bounds[2] <= right and top <= bounds[1] < bounds[3] == bottom
    ):
        raise ValueError(f"{key} lies outside the registered slot")


def _plate_mask(slot: str) -> Image.Image:
    mask = Image.new("L", CANVAS)
    low, high = (0, WALL_END) if slot == "wallpaper" else (WALL_END, CANVAS[1])
    mask.paste(255, (0, low, CANVAS[0], high))
    return mask


def _read_runtime(root: Path) -> dict[Path, Image.Image]:
    paths = [path for job in room_jobs() for path in runtime_paths(job)]
    missing = [
        path.relative_to(RUNTIME).as_posix() for path in paths if not (root / path).is_file()
    ]
    if missing:
        raise ValueError(f"missing room art: {', '.join(missing)}")
    return {path: _runtime_image(root, path) for path in paths}


def _review_tiles(images: dict[Path, Image.Image]) -> dict[str, Image.Image]:
    variants = {**PLATES, **{slot: sheet.pieces for slot, sheet in SHEETS.items()}}
    starter = {slot: next(iter(pieces)) for slot, pieces in variants.items()}
    busy = {slot: list(pieces)[-1] for slot, pieces in variants.items()}
    club = {str(stage): images[club_path(stage)] for stage in STAGES}
    if len({sha256(image.tobytes()).digest() for image in club.values()}) != len(club):
        raise ValueError("clubroom backgrounds must be distinct")
    for slot, pieces in variants.items():
        for key in pieces:
            _check_room_layer(slot, images[room_path(slot, key)], key)
    previews = {"clubroom": _contact_sheet(club)}
    for label, layout in (("starter", starter), ("busy", busy)):
        tiles = {}
        for slot, pieces in variants.items():
            for key in pieces:
                tile = _render_preview(layout | {slot: key}, images)
                tiles[f"{slot}/{key}"] = tile
        previews[label] = _contact_sheet(tiles)
    return previews


def _render_preview(layout: dict[str, str], images: dict[Path, Image.Image]) -> Image.Image:
    canvas = Image.new("RGBA", CANVAS)
    for slot in FURNITURE_ORDER:
        canvas.alpha_composite(images[room_path(slot, layout[slot])])
    return canvas.resize((320, 180), Image.Resampling.LANCZOS)


def _contact_sheet(tiles: dict[str, Image.Image]) -> Image.Image:
    columns = 4
    width, height = 328, 206
    rows = (len(tiles) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * width, rows * height), "#1c2033")
    draw = ImageDraw.Draw(sheet)
    for index, (label, tile) in enumerate(tiles.items()):
        row, col = divmod(index, columns)
        origin = (col * width + 4, row * height + 4)
        sheet.paste(tile.resize((320, 180), Image.Resampling.LANCZOS), origin)
        draw.text((origin[0], origin[1] + 183), label, fill="#ffffff")
    return sheet


def review_art(root: Path) -> dict[str, Image.Image]:
    """Validate all runtime art before preparing the three contact sheets."""
    return _review_tiles(_read_runtime(root))
