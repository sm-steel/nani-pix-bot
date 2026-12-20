"""Export companion runtime sprites with a consistent accessory origin."""

from io import BytesIO

from PIL import Image

from .manifest import ImageJob
from .review import validated_png


def clean_alpha(data: bytes) -> bytes:
    """Remove faint alpha noise from the outermost pixels before sprite validation."""
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if getattr(source, "is_animated", False) or "A" not in source.getbands():
            return data
        image = source.convert("RGBA")
    alpha = image.getchannel("A")
    bounds = alpha.getbbox()
    if bounds is None or min(
        bounds[0], bounds[1], image.width - bounds[2], image.height - bounds[3]
    ):
        return data
    width, height = image.size
    edges = (
        (0, 0, width, 1),
        (0, height - 1, width, height),
        (0, 0, 1, height),
        (width - 1, 0, width, height),
    )
    for edge in edges:
        strip = alpha.crop(edge)
        if any(strip.histogram()[6:]):
            return data
        alpha.paste(0, edge)
    image.putalpha(alpha)
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def export_png(
    job: ImageJob, data: bytes, anchor: tuple[int, int] | None, scale: float = 1.0
) -> bytes:
    """Preserve masters and resize derivatives after safe pixel registration."""
    image = validated_png(job, data)
    if job.accessory_pivot is not None:
        image = _register(job, image, anchor, scale)
    elif anchor is not None or scale != 1.0:
        raise ValueError(f"{job.key} does not use a registration anchor")
    if job.runtime_size is None:
        return data
    size = (job.runtime_size, job.runtime_size)
    stream = BytesIO()
    image.resize(size, Image.Resampling.LANCZOS).save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def _register(
    job: ImageJob, image: Image.Image, anchor: tuple[int, int] | None, scale: float
) -> Image.Image:
    pivot, size = job.accessory_pivot, job.runtime_size
    if anchor is None or pivot is None or size is None:
        raise ValueError(f"{job.key} requires the crown anchor in source pixels")
    x, y = anchor
    if not (0 <= x < image.width and 0 <= y < image.height):
        raise ValueError(f"{job.key} crown anchor lies outside the source image")
    if not 0 < scale <= 1:
        raise ValueError(f"{job.key} registration scale must be greater than zero and at most one")
    width, height = image.size
    scaled = (max(1, round(width * scale)), max(1, round(height * scale)))
    offset = (
        pivot[0] * width // size - round(x * scaled[0] / width),
        pivot[1] * height // size - round(y * scaled[1] / height),
    )
    if scaled != image.size:
        image = image.resize(scaled, Image.Resampling.LANCZOS)
    return _translate(job, image, offset, (width, height))


def _translate(
    job: ImageJob, image: Image.Image, offset: tuple[int, int], size: tuple[int, int]
) -> Image.Image:
    bounds = image.getchannel("A").getbbox()
    if bounds is None:
        raise ValueError(f"{job.key} has no visible subject")
    left, top, right, bottom = bounds
    x, y = offset
    if min(left + x, top + y, size[0] - right - x, size[1] - bottom - y) < 1:
        raise ValueError(f"{job.key} registration would clip the artwork")
    canvas = Image.new("RGBA", size)
    canvas.paste(image, offset)
    return canvas
