"""Finish approved cutouts and validate the numbered static WebP batch."""

import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFilter

from .manifest import FILES

SIDE = 512
MAX_BYTES = 512 * 1024
MARGIN = 20
STROKE = 6
SHADOW_OFFSET = 3


def _decode(data: bytes, filename: str, expected_format: str) -> Image.Image:
    try:
        with Image.open(BytesIO(data), formats=[expected_format]) as image:
            if getattr(image, "is_animated", False):
                raise ValueError(f"{filename} must be a static image")
            return image.convert("RGBA")
    except (OSError, Image.DecompressionBombError):
        raise ValueError(f"{filename} is not a readable {expected_format.lower()}") from None


def _silhouette(
    image: Image.Image, filename: str, *, clear_edges: bool = True
) -> tuple[int, int, int, int]:
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if bounds is None or alpha.getextrema()[0] != 0:
        raise ValueError(f"{filename} must contain visible art and transparent pixels")
    left, top, right, bottom = bounds
    padding = min(left, top, image.width - right, image.height - bottom)
    if clear_edges and padding == 0:
        raise ValueError(f"{filename} must have transparent space around the silhouette")
    return bounds


def _decorate(cutout: Image.Image) -> Image.Image:
    scale = (SIDE - 2 * MARGIN) / max(cutout.size)
    size = (max(1, round(cutout.width * scale)), max(1, round(cutout.height * scale)))
    resized = cutout.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size[0] + 2 * MARGIN, size[1] + 2 * MARGIN))
    canvas.paste(resized, (MARGIN, MARGIN))
    outline = canvas.getchannel("A").filter(ImageFilter.MaxFilter(2 * STROKE + 1))
    shadow = Image.new("L", canvas.size)
    shadow.paste(outline, (0, SHADOW_OFFSET))
    shadow = shadow.filter(ImageFilter.GaussianBlur(3)).point(lambda opacity: opacity * 0.30)
    result = Image.new("RGBA", canvas.size, "black")
    result.putalpha(shadow)
    white = Image.new("RGBA", canvas.size, "white")
    white.putalpha(outline)
    return Image.alpha_composite(Image.alpha_composite(result, white), canvas)


def _encode(image: Image.Image) -> bytes:
    for quality in (None, 95, 90, 85, 80):
        output = BytesIO()
        if quality is None:
            image.save(output, "WEBP", lossless=True, method=6)
        else:
            image.save(output, "WEBP", quality=quality, alpha_quality=100, method=6)
        if output.tell() <= MAX_BYTES:
            return output.getvalue()
    raise ValueError("webp exceeds the 512 kib sticker limit")


def source_cutout(data: bytes, filename: str) -> Image.Image:
    """Validate a transparent source PNG and return its cropped silhouette."""
    image = _decode(data, filename, "PNG")
    return image.crop(_silhouette(image, filename, clear_edges=False))


def finish_cutout(source: Path) -> bytes:
    """Convert one approved PNG cutout into an outlined 512 px WebP."""
    return _encode(_decorate(source_cutout(source.read_bytes(), source.name)))


def check_sticker(data: bytes, name: str) -> Image.Image:
    """Decode a valid static sticker with Telegram-ready dimensions and alpha."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"{name} exceeds the 512 kib sticker limit")
    image = _decode(data, name, "WEBP")
    if max(image.size) != SIDE:
        raise ValueError(f"{name} must have a longest side of exactly {SIDE} px")
    _silhouette(image, name)
    return image


def pixel_digest(image: Image.Image) -> str:
    """Hash visible RGBA pixel data while ignoring RGB under complete transparency."""
    bounds = image.getchannel("A").getbbox()
    visible = image.crop(bounds) if bounds else image
    normalized = Image.alpha_composite(Image.new("RGBA", visible.size), visible)
    digest = hashlib.sha256(f"{visible.width}x{visible.height}:".encode())
    digest.update(normalized.tobytes())
    return digest.hexdigest()


def existing_digest(data: bytes) -> str:
    """Fingerprint a static WebP retrieved from the existing pack."""
    return pixel_digest(_decode(data, "existing sticker", "WEBP"))


def validate_batch(files: dict[str, bytes], *, partial: bool = False) -> dict[str, Image.Image]:
    """Validate numbered files and reject duplicate visible pixels."""
    expected = set(FILES)
    if partial and (not files or set(files) - expected):
        raise ValueError("partial batch must use known sticker numbers")
    if not partial and set(files) != expected:
        raise ValueError("batch must contain exactly stickers/01.webp through stickers/24.webp")
    images: dict[str, Image.Image] = {}
    seen: dict[str, str] = {}
    for name in (name for name in FILES if name in files):
        image = check_sticker(files[name], name)
        digest = pixel_digest(image)
        if digest in seen:
            raise ValueError(f"{name} duplicates {seen[digest]}")
        seen[digest] = name
        images[name] = image
    return images


def read_batch(directory: Path) -> dict[str, bytes]:
    """Read the actual sticker files, including unexpected WebP files for validation."""
    return {
        f"stickers/{path.name}": path.read_bytes()
        for path in (directory / "stickers").iterdir()
        if path.is_file() and path.suffix.casefold() == ".webp"
    }
