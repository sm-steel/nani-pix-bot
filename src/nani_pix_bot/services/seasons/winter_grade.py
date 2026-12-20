"""Warm lights, indigo edges and sparse snow for pixelated New Year stages."""

from random import Random

from PIL import Image, ImageDraw

_AMBER = (255, 164, 71)
_INDIGO = (33, 37, 88)
_SNOW = (211, 228, 249)


def _snow_edges(image: Image.Image, edge: int) -> None:
    rng = Random(27)  # noqa: S311 - fixed visual pattern
    draw = ImageDraw.Draw(image)
    radius = max(1, min(image.size) // 300)
    for left in (0, image.width - edge):
        for _ in range(12):
            x = left + rng.randrange(edge)
            y = rng.randrange(image.height)
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=_SNOW)


def draw(image: Image.Image) -> Image.Image:
    """Grade a stage and keep the snow at its sides."""
    warm = Image.blend(image.convert("RGB"), Image.new("RGB", image.size, _AMBER), 0.08)
    edge = image.width // 6
    if not edge:
        return warm
    weights = [
        round(80 * max(0, edge - min(x, image.width - 1 - x)) / edge) for x in range(image.width)
    ]
    mask = Image.new("L", (image.width, 1))
    mask.putdata(weights)
    warm.paste(_INDIGO, (0, 0, *image.size), mask.resize(image.size))
    _snow_edges(warm, edge)
    return warm
