"""Export companion runtime sprites with a consistent accessory origin."""

from io import BytesIO

from PIL import Image

from .manifest import ImageJob
from .review import validated_png


def export_png(job: ImageJob, data: bytes, anchor: tuple[int, int] | None) -> bytes:
    """Preserve masters and resize derivatives after safe pixel registration."""
    image, cleaned = validated_png(job, data)
    if job.accessory_pivot is not None:
        image = _register(job, image, anchor)
    elif anchor is not None:
        raise ValueError(f"{job.key} does not use a registration anchor")
    if job.runtime_size is None and not cleaned:
        return data
    if job.runtime_size is not None:
        size = (job.runtime_size, job.runtime_size)
        image = image.resize(size, Image.Resampling.LANCZOS)
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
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
