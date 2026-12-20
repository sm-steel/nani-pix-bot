"""Export companion runtime sprites with a consistent accessory origin."""

from io import BytesIO

from PIL import Image

from .manifest import ImageJob
from .review import validated_png


def export_png(
    job: ImageJob, data: bytes, anchor: tuple[int, int] | None, scale: float = 1.0
) -> bytes:
    """Preserve masters and resize derivatives after safe pixel registration."""
    image, cleaned = validated_png(job, data)
    if job.accessory_pivot is not None:
        image = _register(job, image, anchor, scale)
    elif anchor is not None or scale != 1.0:
        raise ValueError(f"{job.key} does not use a registration anchor")
    if job.runtime_size is None and not cleaned:
        return data
    if job.runtime_size is not None:
        size = (job.runtime_size, job.runtime_size)
        image = image.resize(size, Image.Resampling.LANCZOS)
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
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
