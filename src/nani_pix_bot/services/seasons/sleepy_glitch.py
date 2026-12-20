"""Selection and deterministic drawing for New Year's Sleepy Glitches."""

from dataclasses import dataclass
from itertools import pairwise
from random import Random
from typing import Protocol

from PIL import Image, ImageChops, ImageDraw

from nani_pix_bot.seasons.newyear_glitches import GlitchKey
from nani_pix_bot.services import stage_image

CHANCE_PCT = 30
COIN_MULTIPLIER = 2
CLEAN_STAGE = 5
_KEYS = tuple(GlitchKey)
_LID = (19, 17, 35)
_BANDS = 8
_GRID = 3


class RollRng(Protocol):
    """Random draws for selection and the independent render seed."""

    def randrange(self, stop: int, /) -> int: ...
    def getrandbits(self, k: int, /) -> int: ...


@dataclass(frozen=True)
class Glitch:
    """One selected effect and its stored render seed."""

    key: GlitchKey
    seed: int


def roll(rng: RollRng, *, forced: bool) -> Glitch | None:
    """Draw once per activation, with a uniform effect when a glitch occurs."""
    number = rng.randrange(100)
    if not forced and number >= CHANCE_PCT:
        return None
    return Glitch(_KEYS[rng.randrange(len(_KEYS))], rng.getrandbits(63))


def _microsleep(image: Image.Image, strength: float, _rng: Random) -> Image.Image:
    inset = round(image.height * 0.20 * strength)
    output = image.copy()
    if inset:
        draw = ImageDraw.Draw(output)
        draw.rectangle((0, 0, image.width - 1, inset - 1), fill=_LID)
        draw.rectangle((0, image.height - inset, image.width - 1, image.height - 1), fill=_LID)
    return output


def _projector(image: Image.Image, strength: float, rng: Random) -> Image.Image:
    output = image.copy()
    for band in range(_BANDS):
        y = band * image.height // _BANDS
        end = (band + 1) * image.height // _BANDS
        offset = round(rng.uniform(-0.12, 0.12) * image.width * strength)
        if y < end and offset:
            strip = image.crop((0, y, image.width, end))
            output.paste(ImageChops.offset(strip, offset, 0), (0, y))
    return output


def _dream(image: Image.Image, strength: float, _rng: Random) -> Image.Image:
    hue, saturation, value = image.convert("HSV").split()
    steps = round(80 * 256 / 360 * strength)
    hue = hue.point(lambda h: (h + steps) % 256)
    return Image.merge("HSV", (hue, saturation, value)).convert("RGB")


def _tiles(image: Image.Image, strength: float, rng: Random) -> Image.Image:
    if min(image.size) < _GRID:
        return image
    xs = [i * image.width // _GRID for i in range(_GRID + 1)]
    ys = [i * image.height // _GRID for i in range(_GRID + 1)]
    boxes = [(x0, y0, x1, y1) for y0, y1 in pairwise(ys) for x0, x1 in pairwise(xs)]
    order = list(range(len(boxes)))
    rng.shuffle(order)
    if order == list(range(len(boxes))):
        order[0], order[1] = order[1], order[0]
    output = image.copy()
    for (x0, y0, x1, y1), source in zip(boxes, order, strict=True):
        tile = image.crop(boxes[source])
        output.paste(tile.resize((x1 - x0, y1 - y0), Image.Resampling.NEAREST), (x0, y0))
    return Image.blend(image, output, strength)


_EFFECTS = {
    GlitchKey.MICROSLEEP: _microsleep,
    GlitchKey.BROKEN_PROJECTOR: _projector,
    GlitchKey.DREAM_SEQUENCE: _dream,
    GlitchKey.WRONG_CHANNEL: _tiles,
}


def draw(image: Image.Image, glitch: Glitch, stage: int) -> Image.Image:
    """Transform a graded, pixelated image at the given one-based stage."""
    if stage >= CLEAN_STAGE:
        return image
    strength = (CLEAN_STAGE - max(1, stage)) / (CLEAN_STAGE - 1)
    rng = Random(glitch.seed)  # noqa: S311 - deterministic visual effect
    return _EFFECTS[glitch.key](image.convert("RGB"), strength, rng)


def apply(png: bytes, glitch: Glitch, stage: int) -> bytes:
    """Draw on the stage PNG, falling back to the graded PNG on failure."""
    if stage >= CLEAN_STAGE:
        return png
    return stage_image.redraw_or_keep(
        png, lambda image: draw(image, glitch, stage), "glitch", glitch.key
    )
