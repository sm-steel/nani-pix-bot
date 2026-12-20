"""Warm lights, indigo edges and sparse snow for pixelated New Year stages."""

from random import Random

from PIL import Image, ImageDraw

from nani_pix_bot.seasons.newyear_glitches import WINTER_STYLE
from nani_pix_bot.services import stage_image
from nani_pix_bot.services.seasons import glitch_art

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


def _tone(image: Image.Image, edge: int) -> Image.Image:
    warm = Image.blend(image.convert("RGB"), Image.new("RGB", image.size, _AMBER), 0.08)
    if not edge:
        return warm
    weights = [
        round(80 * max(0, edge - min(x, image.width - 1 - x)) / edge) for x in range(image.width)
    ]
    mask = Image.new("L", (image.width, 1))
    mask.putdata(weights)
    warm.paste(_INDIGO, (0, 0, *image.size), mask.resize(image.size))
    return warm


def draw(image: Image.Image) -> Image.Image:
    """Grade a stage using the procedural tint and side snow."""
    edge = image.width // 6
    warm = _tone(image, edge)
    if edge:
        _snow_edges(warm, edge)
    return warm


def draw_with_art(image: Image.Image) -> Image.Image:
    """Add the authored edge lights and snow with a clear puzzle center."""
    layers = glitch_art.grade_layers()
    if layers is None:
        return draw(image)
    lights, snow = (layer.resize(image.size, Image.Resampling.LANCZOS) for layer in layers)
    overlay = Image.alpha_composite(lights, snow)
    alpha = overlay.getchannel("A").point(lambda value: value // 3)
    x, y = image.width // 4, image.height // 5
    alpha.paste(0, (x, y, image.width - x, image.height - y))
    overlay.putalpha(alpha)
    warm = _tone(image, image.width // 6)
    return Image.alpha_composite(warm.convert("RGBA"), overlay).convert("RGB")


def apply_art(png: bytes) -> bytes:
    """Draw the authored winter grade on a pixelated stage."""
    return stage_image.redraw_or_keep(png, draw_with_art, "style", WINTER_STYLE)
