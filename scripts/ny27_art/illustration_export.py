"""Validate illustration candidates and render review and runtime images."""

import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageOps

from .illustration_manifest import GRADE_CLEAR, RUN_ASSETS, Illustration
from .review import candidate_path

_FORMATS = {".jpg": "JPEG", ".webp": "WEBP", ".png": "PNG"}
_SIGNATURES = {
    "nani": (((8, 39), (16, 11), (30, 34), (37, 9), (50, 33), (73, 33)),),
    "hina": (((16, 7), (15, 41)), ((34, 7), (30, 42)), ((8, 23), (38, 21), (58, 12), (78, 20))),
    "rei": (((11, 42), (23, 8), (40, 8), (43, 18), (34, 24), (18, 24), (48, 41), (77, 29)),),
    "souta": (((55, 11), (31, 7), (19, 16), (39, 23), (44, 32), (31, 42), (11, 39), (77, 35)),),
}


def _validate_alpha(spec: Illustration, image: Image.Image) -> None:
    alpha = image.getchannel("A")
    low, high = alpha.getextrema()
    if not spec.alpha:
        if low != 255:
            raise ValueError(f"{spec.job.key} requires an opaque scene")
        return
    bounds = alpha.getbbox()
    if low != 0 or high == 0 or bounds is None:
        raise ValueError(f"{spec.job.key} requires visible art on transparent alpha")
    if spec.job.runtime_size is not None:
        left, top, right, bottom = bounds
        if min(left, top, image.width - right, image.height - bottom) < 1:
            raise ValueError(f"{spec.job.key} has artwork touching the canvas edge")


def _check_grade(key: str, image: Image.Image) -> None:
    left, top, right, bottom = GRADE_CLEAR
    center = (
        int(left * image.width),
        int(top * image.height),
        int(right * image.width),
        int(bottom * image.height),
    )
    alpha = image.getchannel("A")
    if alpha.crop(center).getbbox() is not None:
        raise ValueError(f"{key} obscures the stage center")
    if alpha.getbbox() is None:
        raise ValueError(f"{key} has no visible art after cropping")


def _add_signature(image: Image.Image, character: str) -> None:
    mark = Image.new("RGBA", (90, 50))
    draw = ImageDraw.Draw(mark)
    for stroke in _SIGNATURES[character]:
        draw.line(stroke, fill="#ffe1aa", width=4, joint="curve")
    x, y = image.width - 128, image.height - 82
    image.paste(mark, (x, y), mark)


def render_candidate(spec: Illustration, data: bytes) -> Image.Image:
    """Validate a single PNG and apply its approved crop and signature instructions."""
    width, height = (int(part) for part in spec.job.size.split("x"))
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if source.size != (width, height) or getattr(source, "is_animated", False):
            raise ValueError(f"{spec.job.key} requires one {spec.job.size} png")
        image = source.convert("RGBA")
    _validate_alpha(spec, image)
    headroom = spec.group == "friendship" and spec.job.output.stem in {"portrait", "signed"}
    center = (0.5, 0.0 if headroom else 0.5)
    canvas = ImageOps.fit(image, spec.dimensions, Image.Resampling.LANCZOS, centering=center)
    if spec.alpha and spec.job.runtime_size is None:
        _check_grade(spec.job.key, canvas)
    if spec.signature is not None:
        _add_signature(canvas, spec.signature)
    return canvas if spec.alpha else canvas.convert("RGB")


def _framed_portrait(image: Image.Image) -> Image.Image:
    framed = ImageOps.expand(image, border=9, fill="#d7a45e")
    framed = ImageOps.expand(framed, border=15, fill="#35213d")
    return framed.resize(image.size, Image.Resampling.LANCZOS)


def _encoded(image: Image.Image, path: Path) -> bytes:
    out = BytesIO()
    image.save(out, format=_FORMATS[path.suffix], quality=90, optimize=True)
    return out.getvalue()


def save_reviewed(path: Path, data: bytes) -> None:
    """Publish a complete file atomically and allow identical retries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
    try:
        temporary.write_bytes(data)
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise FileExistsError(
                    f"{path.name} already exists with different content"
                ) from None
    finally:
        temporary.unlink()


def export_approved(spec: Illustration, root: Path) -> tuple[Path, ...]:
    """Publish the explicitly approved candidate and any framed portrait variant."""
    image = render_candidate(spec, (root / candidate_path(spec.job)).read_bytes())
    output = spec.job.output
    framed = spec.framed_output
    exports = [(output, _encoded(image, output))]
    if framed is not None:
        exports.append((framed, _encoded(_framed_portrait(image), framed)))
    for path, data in exports:
        save_reviewed(root / path, data)
    return tuple(path for path, _ in exports)


def _review_tiles(spec: Illustration, artwork: Image.Image) -> Image.Image:
    tile = Image.new("RGB", (380, 156), "#25223e")
    full = ImageOps.contain(artwork, (204, 114), Image.Resampling.LANCZOS)
    mask = full.getchannel("A") if full.mode == "RGBA" else None
    tile.paste(full, ((204 - full.width) // 2, 26), mask)
    if spec.group.startswith("album/"):
        thumbnail = ImageOps.contain(artwork, (80, 45), Image.Resampling.LANCZOS)
        tile.paste(thumbnail, (212, 26))
    if not spec.alpha and spec.group != "season":
        framed = _framed_portrait(artwork) if spec.framed_output else artwork
        poster = ImageOps.contain(framed, (72, 53), Image.Resampling.LANCZOS)
        tile.paste(poster, (300, 26 + (53 - poster.height) // 2))
    label = spec.job.output.relative_to(RUN_ASSETS)
    ImageDraw.Draw(tile).text((8, 6), label.as_posix(), fill="#fff1df")
    return tile


def review_sheet(specs: tuple[Illustration, ...], root: Path) -> Image.Image:
    """Render a contact sheet of actual candidates and their key crops."""
    if not specs:
        raise ValueError("review group is empty")
    sources = tuple(root / candidate_path(spec.job) for spec in specs)
    missing = [
        spec.job.key for spec, path in zip(specs, sources, strict=True) if not path.is_file()
    ]
    if missing:
        raise ValueError(f"review group is missing candidates for {', '.join(missing)}")
    width, height = 380, 156
    sheet = Image.new("RGB", (2 * width, ((len(specs) + 1) // 2) * height), "#25223e")
    for index, (spec, source) in enumerate(zip(specs, sources, strict=True)):
        tile = _review_tiles(spec, render_candidate(spec, source.read_bytes()))
        sheet.paste(tile, (index % 2 * width, index // 2 * height))
    return sheet
