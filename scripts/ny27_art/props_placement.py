"""Calibrate accessory dimensions and positions against registered companion sprites."""

from io import BytesIO

from PIL import Image

from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.review import validated_png

# Visible width and center in companion runtime pixels.
_FITS = {
    "scarf": (
        (135, 193, 375),
        (92, 251, 330),
        (104, 226, 380),
        (110, 258, 414),
        (110, 201, 356),
        (76, 247, 326),
    ),
    "bell": (
        (130, 195, 361),
        (76, 250, 316),
        (88, 225, 370),
        (107, 257, 407),
        (92, 202, 350),
        (70, 248, 316),
    ),
    "earmuffs": (
        (218, 228, 230),
        (166, 248, 204),
        (183, 250, 240),
        (202, 257, 251),
        (186, 233, 221),
        (126, 255, 213),
    ),
    "star": (
        (82, 309, 228),
        (70, 298, 218),
        (76, 291, 251),
        (82, 322, 267),
        (76, 289, 243),
        (60, 283, 213),
    ),
    "beret": ((164, 232, 179),),
    "leaf_crown": ((148, 247, 189),),
    "mittens": ((124, 234, 350),),
    "visor": ((188, 261, 314),),
    "cape": ((154, 315, 324),),
    "halo": ((158, 255, 54),),
    "bow": ((96, 296, 222),),
    "blossom": ((84, 300, 228),),
    "crystal": ((76, 294, 254),),
    "antenna": ((145, 260, 182),),
    "blanket": ((159, 323, 329),),
    "comet": ((82, 285, 178),),
}


def register_accessory(job: ImageJob, data: bytes, pet_index: int) -> tuple[bytes, tuple[int, int]]:
    """Scale and position the visible overlay on the matching pet canvas."""
    image = validated_png(job, data)
    bounds = image.getchannel("A").getbbox()
    runtime = job.runtime_size
    pivot = job.accessory_pivot
    if bounds is None or runtime is None or pivot is None:
        raise ValueError(f"{job.key} is missing accessory registration data")
    icon = image.crop(bounds)
    scale = image.width / runtime
    width, x, y = _FITS[job.output.stem][pet_index]
    target_width = round(width * scale)
    target_height = max(1, round(icon.height * target_width / icon.width))
    icon = icon.resize((target_width, target_height), Image.Resampling.LANCZOS)
    left = round(x * scale) - target_width // 2
    top = round(y * scale) - target_height // 2
    if min(left, top, image.width - left - target_width, image.height - top - target_height) < 1:
        raise ValueError(f"{job.key} calibrated accessory would clip")
    canvas = Image.new("RGBA", image.size)
    canvas.paste(icon, (left, top))
    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue(), (round(pivot[0] * scale), round(pivot[1] * scale))
