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


def export_png(job: ImageJob, data: bytes, anchor: tuple[int, int] | None) -> bytes:
    """Preserve masters and resize derivatives after safe pixel registration."""
    image = validated_png(job, data)
    if job.accessory_pivot is not None:
        image = _register(job, image, anchor)
    elif anchor is not None:
        raise ValueError(f"{job.key} does not use a registration anchor")
    if job.runtime_size is None:
        return data
    size = (job.runtime_size, job.runtime_size)
    stream = BytesIO()
    image.resize(size, Image.Resampling.LANCZOS).save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def _register(job: ImageJob, image: Image.Image, anchor: tuple[int, int] | None) -> Image.Image:
    pivot, size = job.accessory_pivot, job.runtime_size
    if anchor is None or pivot is None or size is None:
        raise ValueError(f"{job.key} requires the crown anchor in source pixels")
    x, y = anchor
    if not (0 <= x < image.width and 0 <= y < image.height):
        raise ValueError(f"{job.key} crown anchor lies outside the source image")
    offset = (pivot[0] * image.width // size - x, pivot[1] * image.height // size - y)
    return _translate(job, image, offset)


def _translate(job: ImageJob, image: Image.Image, offset: tuple[int, int]) -> Image.Image:
    bounds = image.getchannel("A").getbbox()
    if bounds is None:
        raise ValueError(f"{job.key} has no visible subject")
    left, top, right, bottom = bounds
    x, y = offset
    if min(left + x, top + y, image.width - right - x, image.height - bottom - y) < 1:
        raise ValueError(f"{job.key} registration would clip the artwork")
    canvas = Image.new("RGBA", image.size)
    canvas.paste(image, offset)
    return canvas
