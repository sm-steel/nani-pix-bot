"""Prepare near-transparent Platform PNG edges for strict prop validation."""

from io import BytesIO

from PIL import Image

_CLEAN_ALPHA = [0] * 16 + list(range(16, 256))


def clear_alpha_noise(data: bytes) -> bytes:
    """Zero stray alpha below 6% while preserving the drawn subject."""
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if source.mode != "RGBA" or getattr(source, "is_animated", False):
            return data
        image = source.copy()
    image.putalpha(image.getchannel("A").point(_CLEAN_ALPHA))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
