"""Timed New Year reveals using the puzzle image and procedural masks."""

import math
from collections.abc import Callable, Iterator
from functools import partial

from PIL import Image, ImageChops, ImageDraw

from nani_pix_bot.models.enums import RevealEffect
from nani_pix_bot.services.easing import smoothstep
from nani_pix_bot.services.reveal import encode

_Scene = list[Image.Image]  # pixelated stages, then the clear image
_Paint = Callable[[_Scene, float], Image.Image]
_LENGTH = 42  # moving frames between the opening hold and the clear frame
_INK = (28, 23, 49)
_AMBER = (255, 202, 132)


def _channel(scene: _Scene, t: float) -> Image.Image:
    """Tune through the pixelated stages with a rolling horizontal tear."""
    at = t * (len(scene) - 1)
    index = int(at)
    phase = at - index
    front, next_stage = scene[index : index + 2]
    w, h = front.size
    frame = Image.blend(front, next_stage, smoothstep(phase))
    y = round(h * phase)
    band = max(1, h // 12)
    box = (0, max(0, y - band), w, min(h, y + band))
    offset = round(w * 0.10 * math.sin(math.pi * phase) * (1 - t))
    frame.paste(ImageChops.offset(frame.crop(box), offset, 0), box[:2])
    return frame


def _film(scene: _Scene, t: float) -> Image.Image:
    """Advance the clear frame into view behind a perforated film leader."""
    front, clear = scene[0], scene[-1]
    w, h = clear.size
    width = max(2, w // 12)
    cut = round(w - (w + width) * smoothstep(t))
    frame = front.copy()
    x = max(0, cut)
    frame.paste(clear.crop((0, 0, w - x, h)), (x, 0))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((cut - width, 0, cut - 1, h - 1), fill=_INK)
    step = max(4, h // 9)
    for y in range(step // 2, h, step):
        draw.rectangle((cut - 3 * width // 4, y, cut - width // 4 - 1, y + step // 4), fill=_AMBER)
    return frame


def _projector(scene: _Scene, t: float) -> Image.Image:
    """Open the projector's light cone into a clear picture."""
    front, clear = scene[0], scene[-1]
    w, h = clear.size
    mask = Image.new("L", clear.size)
    draw = ImageDraw.Draw(mask)
    radius = smoothstep(t) * 0.83
    for rim, alpha in ((1.12, 72), (1.06, 170), (1, 255)):
        x, y = w * radius * rim, h * radius * rim
        draw.ellipse((w / 2 - x, h / 2 - y, w / 2 + x, h / 2 + y), fill=alpha)
    dark = Image.blend(front, Image.new("RGB", front.size, _INK), 0.5 * math.sin(math.pi * t))
    return Image.composite(clear, dark, mask)


def _manga(scene: _Scene, t: float) -> Image.Image:
    """Reveal four panels in reading order and dissolve their gutters."""
    front, clear = scene[0], scene[-1]
    w, h = clear.size
    frame = front.copy()
    for i, (x0, x1, y0, y1) in enumerate(
        (
            (0, w // 2, 0, h // 2),
            (w // 2, w, 0, h // 2),
            (0, w // 2, h // 2, h),
            (w // 2, w, h // 2, h),
        )
    ):
        reach = round((x1 - x0) * smoothstep(2.5 * t - 0.36 * i))
        box = (x0, y0, x0 + reach, y1)
        frame.paste(clear.crop(box), box[:2])
    ink = ImageDraw.Draw(frame)
    gutter = max(1, round(min(w, h) * 0.016 * math.sin(math.pi * t)))
    ink.line((w // 2, 0, w // 2, h), fill=(248, 238, 219), width=gutter)
    ink.line((0, h // 2, w, h // 2), fill=(248, 238, 219), width=gutter)
    return Image.blend(frame, clear, smoothstep((t - 0.83) / 0.17))


def _curtain(scene: _Scene, t: float) -> Image.Image:
    """Close indigo curtains over the puzzle and reopen them on the reveal."""
    w, h = scene[0].size
    frame = scene[0 if t < 0.42 else -1].copy()
    cover = smoothstep(min(t / 0.42, (1 - t) / 0.58))
    width = math.ceil(w * cover / 2)
    draw = ImageDraw.Draw(frame)
    folds = ((71, 41, 90), (42, 26, 65), (57, 34, 81), (37, 24, 58), (61, 38, 82))
    for i, color in enumerate(folds):
        left, right = width * i // len(folds), width * (i + 1) // len(folds)
        if right > left:
            draw.rectangle((left, 0, right - 1, h - 1), fill=color)
            draw.rectangle((w - right, 0, w - left - 1, h - 1), fill=color)
    return frame


_PAINTERS: dict[RevealEffect, _Paint] = {
    RevealEffect.CHANNEL_SWITCH: _channel,
    RevealEffect.FILM_STRIP: _film,
    RevealEffect.PROJECTOR: _projector,
    RevealEffect.MANGA_PANELS: _manga,
    RevealEffect.CURTAIN_CALL: _curtain,
}


def frames(
    original: Image.Image, stages: list[Image.Image], effect: RevealEffect
) -> Iterator[bytes]:
    """Stream RGB frames with exact pixelated and clear endpoints."""
    scene = [*stages, original]
    paint = _PAINTERS[effect]
    yield stages[0].tobytes()
    for index in range(1, _LENGTH + 1):
        yield paint(scene, index / (_LENGTH + 1)).tobytes()
    yield original.tobytes()


def _render(
    effect: RevealEffect,
    original: Image.Image,
    stages: list[Image.Image],
    mascot: encode.Still | None = None,
) -> bytes:
    return encode.encode_part1(
        frames(original, stages, effect), original.size, encode.Part1Options(mascot=mascot)
    )


RENDERERS = {effect: partial(_render, effect) for effect in _PAINTERS}
