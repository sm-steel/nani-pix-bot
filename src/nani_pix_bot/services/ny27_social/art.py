"""Pillow adapters for transparent companion art and registered accessories."""

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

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
    """Resolve the season-relative sprite and fitted accessory used by room and game media."""
    directory = Path("companions") / look.key
    body = directory / f"{look.pose}.png"
    if look.appearance and look.pose is Pose.IDLE and (ART / directory / "bond.png").is_file():
        body = directory / "bond.png"
    if look.accessory is None:
        return body.as_posix(), None
    filename = f"{look.accessory}.png"
    fitted = directory / "accessories" / filename
    accessory = fitted if (ART / fitted).is_file() else Path("companions/accessories") / filename
    return body.as_posix(), accessory.as_posix()


def sprite(look: CompanionArt, size: tuple[int, int]) -> Image.Image | None:
    """Fit a registered pet and accessory together within the allocated bounds."""
    body_key, accessory_key = asset_keys(look)
    body = _read(ART / body_key)
    if body is None and not body_key.endswith("/idle.png"):
        body = _read(ART / "companions" / look.key / "idle.png")
    if body is None:
        return None
    if accessory_key and (accessory := _read(ART / accessory_key)) is not None:
        body = Image.alpha_composite(body, accessory.resize(body.size, Image.Resampling.LANCZOS))
    bounds = body.getbbox()
    if bounds is None:
        return None
    return ImageOps.contain(body.crop(bounds), size, Image.Resampling.LANCZOS)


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


def puzzle_still(
    data: bytes, look: CompanionArt | None, *, reaction: Image.Image | None = None
) -> bytes:
    """Put optional art in a shared footer outside the screenshot pixels."""
    if look is None and reaction is None:
        return data
    with Image.open(BytesIO(data)) as original:
        width, height = original.size
        strip = min(max(1, round(height * 0.20)), max(1, width // 3))
        inset = strip // 10
        bounds = (min(width - inset, strip * 2), strip - 2 * inset)
        if reaction is not None and width > 2 * inset + 1:
            reaction = ImageOps.contain(
                reaction, (width // 2 - inset, bounds[1]), Image.Resampling.LANCZOS
            )
            bounds = (min(bounds[0], width // 2 - inset), bounds[1])
        else:
            reaction = None
        pet = sprite(look, bounds) if look is not None else None
        if pet is None and reaction is None:
            return data
        canvas = Image.new("RGBA", (width, height + strip), (39, 36, 61))
        canvas.paste(original, (0, 0))
        if reaction is not None:
            canvas.alpha_composite(reaction, (inset, height + (strip - reaction.height) // 2))
        if pet is not None:
            position = (width - pet.width - inset, height + (strip - pet.height) // 2)
            canvas.alpha_composite(pet, position)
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
