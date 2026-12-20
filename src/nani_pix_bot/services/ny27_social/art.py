"""Pillow adapters for transparent companion art and registered accessories."""

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from nani_pix_bot.services import sprites
from nani_pix_bot.services.ny27_social.catalogue import ART


class Pose(StrEnum):
    """The eight shipped companion poses."""

    IDLE = "idle"
    SLEEPING = "sleeping"
    HAPPY = "happy"
    EXCITED = "excited"
    CONFUSED = "confused"
    SAD = "sad"
    CELEBRATING = "celebrating"
    SPECIAL = "special"


@dataclass(frozen=True)
class CompanionArt:
    """The content IDs needed to draw a pet, with no database access."""

    key: str
    pose: Pose
    accessory: str | None = None
    appearance: bool = False


@lru_cache(maxsize=96)
def _read(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as source:
            return source.convert("RGBA")
    except OSError:
        sprites.log_missing(str(path.relative_to(ART)), "drawing without this art")
        return None


def asset_keys(look: CompanionArt) -> tuple[str, str | None]:
    """Resolve the packaged sprite and fitted accessory paths."""
    pose = "bond" if look.appearance and look.pose is Pose.IDLE else look.pose
    accessory = _accessory_key(look.key, look.accessory) if look.accessory else None
    return f"companions/{look.key}/{pose}.png", accessory


def _accessory_key(pet: str, accessory: str) -> str:
    fitted = f"companions/{pet}/accessories/{accessory}.png"
    return fitted if (ART / fitted).is_file() else f"companions/accessories/{accessory}.png"


def sprite(look: CompanionArt, size: tuple[int, int]) -> Image.Image | None:
    """Fit a registered pet and accessory together within the allocated bounds."""
    body_key, accessory_key = asset_keys(look)
    body = _read(ART / body_key) or _read(ART / "companions" / look.key / "idle.png")
    if body is None:
        return None
    if accessory_key:
        accessory = _read(ART / accessory_key)
        if accessory is not None:
            body = Image.alpha_composite(
                body, accessory.resize(body.size, Image.Resampling.LANCZOS)
            )
    return ImageOps.contain(body, size, Image.Resampling.LANCZOS)


def png(image: Image.Image) -> bytes:
    """Serialize a composed still."""
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def gallery_art(look: CompanionArt, *, portrait: bool = False) -> bytes | None:
    """Return pet preview art sized for a private Telegram photo."""
    image = _read(ART / "companions" / look.key / "portrait.png") if portrait else None
    image = (
        sprite(look, (480, 480))
        if image is None
        else ImageOps.contain(image, (480, 480), Image.Resampling.LANCZOS)
    )
    if image is None:
        return None
    canvas = Image.new("RGBA", (512, 512), (47, 42, 77))
    canvas.alpha_composite(image, ((512 - image.width) // 2, (512 - image.height) // 2))
    return png(canvas)


def puzzle_still(data: bytes, look: CompanionArt | None) -> bytes:
    """Put the pet in a footer entirely outside the screenshot pixels."""
    if look is None:
        return data
    with Image.open(BytesIO(data)) as original:
        width, height = original.size
        strip = min(max(1, round(height * 0.20)), max(1, width // 3))
        pet = sprite(look, (min(width, strip * 2), strip))
        if pet is None:
            return data
        canvas = Image.new("RGBA", (width, height + strip), (39, 36, 61))
        canvas.paste(original, (0, 0))
        canvas.alpha_composite(pet, (width - pet.width, height + (strip - pet.height) // 2))
    return png(canvas)


def reveal_sprite(canvas: Image.Image, look: CompanionArt) -> None:
    """Place the companion above the clear reveal's bottom caption and badge."""
    inset = max(3, canvas.height // 32)
    pet = sprite(look, (max(1, canvas.width // 4), max(1, canvas.height // 4)))
    if pet is not None:
        canvas.alpha_composite(pet, (max(0, canvas.width - inset - pet.width), inset))


def reveal_still(data: bytes, look: CompanionArt | None) -> bytes:
    """Apply the same ending art to the photo fallback."""
    if look is None:
        return data
    with Image.open(BytesIO(data)) as original:
        canvas = original.convert("RGBA")
    reveal_sprite(canvas, look)
    return png(canvas)


def frame_portrait(path: Path) -> bytes:
    """Build the framed friendship portrait from the final portrait art."""
    with Image.open(path) as source:
        face = ImageOps.fit(source.convert("RGB"), (424, 424), Image.Resampling.LANCZOS)
    frame = Image.new("RGB", (480, 480), (57, 41, 58))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((8, 8, 471, 471), outline=(222, 169, 99), width=6)
    draw.rectangle((22, 22, 457, 457), fill=(248, 226, 189))
    frame.paste(face, (28, 28))
    return png(frame)
