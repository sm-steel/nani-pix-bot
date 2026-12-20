"""Seeded New Year win particles on the reveal's existing overlay canvas."""

import math
import random
from collections.abc import Callable
from functools import partial
from typing import NamedTuple

from PIL import ImageDraw

from nani_pix_bot.services.reveal import encode, overlay_canvas

_FRAMES = 54
_ICE = (213, 237, 255)
_GOLD = (255, 208, 128)
_PINK = (255, 157, 212)
_MINT = (142, 237, 227)
_Paint = Callable[[ImageDraw.ImageDraw, int, int], None]
_Scene = Callable[[int, int, int], _Paint]


class _Speck(NamedTuple):
    x: float
    y: float
    speed: float
    radius: float
    phase: float


def _specks(count: int, w: int, h: int, unit: int, seed: int) -> list[_Speck]:
    rng = random.Random(seed)  # noqa: S311 - seeded visual particles
    return [
        _Speck(
            rng.uniform(0, w),
            rng.uniform(0, h),
            rng.uniform(0.018, 0.045) * unit,
            rng.uniform(0.027, 0.075) * unit,
            rng.uniform(0, math.tau),
        )
        for _ in range(count)
    ]


def _snow(w: int, h: int, unit: int, *, pixels: bool = False) -> _Paint:
    particles = _specks(48 if pixels else 26, w, h, unit, seed=121)
    drift = 3.2 if pixels else 0.45
    fall = 1.6 if pixels else 0.75

    def paint(draw: ImageDraw.ImageDraw, frame: int, alpha: int) -> None:
        shape = draw.rectangle if pixels else draw.ellipse
        for p in particles:
            x = (p.x + p.speed * frame * drift + math.sin(p.phase + frame / 10) * unit / 9) % w
            y = (p.y + p.speed * frame * fall) % h
            r = p.radius
            shape((x - r, y - r, x + r, y + r), fill=(*_ICE, round(alpha * 0.82)))

    return paint


def _soda(w: int, h: int, unit: int) -> _Paint:
    bubbles = _specks(28, w, h, unit, seed=168)
    line = max(1, unit // 32)

    def paint(draw: ImageDraw.ImageDraw, frame: int, alpha: int) -> None:
        for bubble in bubbles:
            x = bubble.x + math.sin(bubble.phase + frame / 7) * unit / 6
            y = (bubble.y - bubble.speed * frame * 1.65) % h
            r = bubble.radius * 1.8
            colors = (*_MINT, round(alpha * 0.85))
            draw.ellipse((x - r, y - r, x + r, y + r), outline=colors, width=line)
            draw.ellipse((x - r / 2, y - r / 2, x, y), fill=(*_ICE, alpha))

    return paint


def _fireworks(w: int, h: int, unit: int) -> _Paint:
    bursts = ((0.16, 0.55, 0, _GOLD), (0.34, 0.44, 11, _PINK), (0.57, 0.34, 22, _MINT))
    rays = _specks(22, w, h, unit, seed=245)
    line = max(1, unit // 32)

    def paint(draw: ImageDraw.ImageDraw, frame: int, alpha: int) -> None:
        for x, y, start, color in bursts:
            life = (frame - start) / 30
            if not 0 <= life < 1:
                continue
            cx, cy = x * w, y * h + unit * life**2 * 0.24
            opacity = round(alpha * (1 - life**1.5))
            for ray in rays:
                travel = ray.speed * 28 * (1 - (1 - life) ** 2)
                dx, dy = math.cos(ray.phase) * travel, math.sin(ray.phase) * travel
                draw.line(
                    (cx + dx * 0.8, cy + dy * 0.8, cx + dx, cy + dy),
                    fill=(*color, opacity),
                    width=line,
                )

    return paint


def _stars(w: int, h: int, unit: int) -> _Paint:
    stars = _specks(9, round(w * 0.48), round(h * 0.30), unit, seed=331)
    line = max(1, unit // 30)

    def paint(draw: ImageDraw.ImageDraw, frame: int, alpha: int) -> None:
        for i, star in enumerate(stars):
            life = (frame - i * 4) / 20
            if not 0 <= life <= 1:
                continue
            x = star.x + w * life * 0.23
            y = star.y + h * (0.25 + life * 0.32)
            a = round(alpha * math.sin(math.pi * life))
            r = max(1, star.radius * 1.3)
            draw.line((x - unit * 0.55, y - unit * 0.35, x, y), fill=(*_GOLD, a), width=line)
            draw.line((x - 2 * r, y, x + 2 * r, y), fill=(*_ICE, a), width=line)
            draw.line((x, y - 2 * r, x, y + 2 * r), fill=(*_ICE, a), width=line)

    return paint


def _clip(scene: _Scene, height: int) -> tuple[bytes, tuple[int, int]]:
    size = overlay_canvas.clip_size(height)
    scale = overlay_canvas.SS
    paint = scene(size[0] * scale, size[1] * scale, height * scale)
    pixels = overlay_canvas.render(size, height, _FRAMES, paint)
    return encode.encode_rgba_clip(pixels, size), size


OVERLAYS: dict[str, Callable[[int], tuple[bytes, tuple[int, int]]]] = {
    "snowfall": partial(_clip, _snow),
    "sparkling_soda": partial(_clip, _soda),
    "midnight_fireworks": partial(_clip, _fireworks),
    "shooting_stars": partial(_clip, _stars),
    "pixel_snowstorm": partial(_clip, partial(_snow, pixels=True)),
}
