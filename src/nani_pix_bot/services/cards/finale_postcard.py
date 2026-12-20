"""Compose a finale postcard from frozen personal values and resolved local art."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO

from loguru import logger
from PIL import Image, ImageDraw, ImageOps

from nani_pix_bot.services import i18n, mascot
from nani_pix_bot.services.cards.glass import gradient, with_grid
from nani_pix_bot.services.cards.render import CARD_SIZE, _cover, _fit, _png, _wrap, font

__all__ = [
    "ClubFriend",
    "PostcardArt",
    "PostcardSnapshot",
    "compose_postcard",
    "friendship_leader",
]

_PAPER = "#fff0d9"
_INK = "#332744"
_AMBER = "#d58255"


class ClubFriend(StrEnum):
    """Friendship keys used by the postcard copy."""

    NANI = "nani"
    HINA = "hina"
    REI = "rei"
    SOUTA = "souta"


_CLUB_ORDER = (ClubFriend.NANI, ClubFriend.HINA, ClubFriend.REI, ClubFriend.SOUTA)


def friendship_leader(scores: Mapping[str, int]) -> ClubFriend | None:
    """Pick the highest positive friendship score, breaking ties in club order."""
    best = max(_CLUB_ORDER, key=lambda friend: scores.get(friend, 0))
    return best if scores.get(best, 0) > 0 else None


@dataclass(frozen=True)
class PostcardSnapshot:
    """Display name, selected friend and verified counts captured at finalization."""

    name: str
    friend: ClubFriend | None
    played: int
    hosted: int
    won: int


@dataclass(frozen=True)
class PostcardArt:
    """Resolved asset bytes for the frozen selection, with optional slots."""

    banner: bytes | None = None
    frame: bytes | None = None
    costume: bytes | None = None
    companion: bytes | None = None
    keepsake: bytes | None = None
    seal: bytes | None = None


def _read_layer(data: bytes | None) -> Image.Image | None:
    if data is None:
        return None
    try:
        with Image.open(BytesIO(data)) as image:
            return image.convert("RGBA")
    except OSError:
        logger.warning("postcard art is unreadable")
        return None


def _place(canvas: Image.Image, art: Image.Image | None, box: tuple[int, int, int, int]) -> None:
    if art is None:
        return
    x, y, width, height = box
    layer = ImageOps.contain(art, (width, height), Image.Resampling.LANCZOS)
    canvas.alpha_composite(layer, (x + (width - layer.width) // 2, y + height - layer.height))


def _illustrated_canvas(art: PostcardArt) -> Image.Image:
    backdrop = _cover(art.banner, CARD_SIZE) if art.banner is not None else None
    if backdrop is None:
        backdrop = with_grid(gradient(CARD_SIZE))
    image = backdrop.convert("RGBA")
    frame = _read_layer(art.frame)
    if frame is not None:
        image.alpha_composite(ImageOps.fit(frame, CARD_SIZE))
    costume = _read_layer(art.costume) or mascot.sized(mascot.Pose.WIN, 375)
    _place(image, costume, (727, 109, 414, 433))
    _place(image, _read_layer(art.keepsake), (738, 58, 130, 116))
    _place(image, _read_layer(art.companion), (722, 387, 180, 161))
    return image


def _render(art: PostcardArt, title: str, name: str, greeting: str, highlights: str) -> bytes:
    image = _illustrated_canvas(art)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((45, 50, 704, 580), radius=20, fill=_PAPER)
    draw.line((88, 433, 663, 433), fill=_AMBER, width=3)
    title_font = font(41, bold=True)
    name_font = font(34, bold=True)
    draw.text((88, 104), _fit(draw, title, title_font, 572), font=title_font, fill=_INK)
    draw.text((88, 177), _fit(draw, name, name_font, 572), font=name_font, fill=_INK)
    body = font(25)
    for row, line in enumerate(_wrap(draw, greeting, body, 570)):
        draw.text((88, 258 + row * 42), line, font=body, fill=_INK)
    draw.text((88, 463), _fit(draw, highlights, body, 572), font=body, fill=_INK)
    _place(image, _read_layer(art.seal), (1024, 498, 124, 92))
    return _png(image.convert("RGB"))


def compose_postcard(snapshot: PostcardSnapshot, art: PostcardArt, lang: str) -> tuple[bytes, str]:
    """Return a PNG and localized caption from the supplied frozen inputs."""
    name = " ".join(snapshot.name.split())
    if len(name) > 64:
        name = name[:63] + "…"
    friend = snapshot.friend.value if snapshot.friend is not None else "club"
    greeting = i18n.t(f"postcard.greeting.{friend}", lang)
    title = i18n.t("postcard.title", lang)
    highlights = i18n.t(
        "postcard.highlights",
        lang,
        played=snapshot.played,
        hosted=snapshot.hosted,
        won=snapshot.won,
    )
    caption = "\n".join((title, name, greeting, highlights))
    return _render(art, title, name, greeting, highlights), caption
