"""Define the image requests and geometry for New Year room art."""

from dataclasses import dataclass
from pathlib import Path

from .manifest import CLUB, MASCOT, NANI, ImageJob
from .platform import image_fields
from .review import candidate_path

RUNTIME = Path("src/nani_pix_bot/assets/seasons/newyear_1")
CANVAS = (1600, 900)
WALL_END = 530
SIZE = "1536x1024"
Box = tuple[int, int, int, int]
ANCHORS = {
    "poster_1": (215, 130, 245, 180),
    "poster_2": (495, 130, 245, 180),
    "portrait": (1155, 135, 205, 180),
    "trophy_1": (1130, 365, 110, 125),
    "trophy_2": (1280, 365, 110, 125),
    "pet": (1130, 645, 290, 190),
}
CLUB_PETS = tuple(
    (220 + col * 295, 535 + row * 150, 260, 145) for row in range(2) for col in range(4)
)

_STYLE = (
    "Original cozy anime background painting for a Japanese winter anime club, softly "
    "textured cel shading, warm amber interior highlights, indigo shadows, soft CRT cyan "
    "and peach dawn accents. Use clear silhouettes and no letters, digits, logos or watermark."
)
_VIEW = (
    "Fixed frontal interior camera with a slight downward view, a flat back wall, "
    "a horizontal wall-floor junction, and shallow depth toward the lower edge. "
    "Keep the middle and perimeter dim enough for foreground artwork to read on a phone."
)
PLATES = {
    "wallpaper": {
        "cream": "Warm ivory plaster with a subtle smooth matte finish.",
        "indigo": "Rich indigo wall painted with subtle blue tonal variation.",
        "sunrise": "Muted peach and pale gold ombre plaster.",
        "snow": "Cool pale blue wall with sparse frosted snow motifs along the far edges.",
    },
    "floor": {
        "wood": "Honey-colored wood boards with subdued visible grain.",
        "tatami": "Ochre woven tatami mats with restrained dark fabric borders.",
        "checker": "Muted cream and slate checker tiles in frontal perspective.",
    },
}


@dataclass(frozen=True)
class FurnitureSheet:
    """Ordered sheet cells and the slot's output extent in canvas pixels."""

    box: Box
    columns: int
    pieces: dict[str, str]
    direction: str = ""


SHEETS = {
    "table": FurnitureSheet(
        (425, 515, 1050, 760),
        2,
        {
            "desk": "simple oak writing desk",
            "low_table": "low lacquered oval tea table",
            "kotatsu": "heated low table with a quilted indigo blanket",
            "cafe": "round cafe table with a slender pedestal",
        },
    ),
    "seating": FurnitureSheet(
        (555, 687, 1105, 865),
        2,
        {
            "cushion": "broad saffron floor cushion",
            "beanbag": "plum beanbag with stitched corners",
            "sofa": "low two-seat blue velvet sofa",
            "gaming_chair": "compact navy gaming chair with muted cyan piping",
        },
        "Show chair fronts at a slight angle toward the tabletop.",
    ),
    "screen": FurnitureSheet(
        (338, 348, 705, 545),
        2,
        {
            "crt": "compact rounded CRT television with a dim cyan screen",
            "projector": "small vintage projector with its lens facing front, no light beam",
            "widescreen": "wide slim monitor with a quiet blue screen",
        },
    ),
    "shelf": FurnitureSheet(
        (1080, 279, 1450, 574),
        2,
        {
            "pine": "wide pine shelving unit",
            "manga": "wide maple bookcase with manga spines in the lower cubbies",
            "glass": "wide glass cabinet with subtle gleams and opaque frame",
            "trophy": "wide dark-wood display hutch with golden trim",
        },
        "Make each cabinet wide and nearly fill its cell. Leave the top display bay clear "
        "across its width, with a ledge about 60 percent of the way down and details below.",
    ),
    "light": FurnitureSheet(
        (755, 25, 1140, 128),
        2,
        {
            "desk_lamp": "compact brass swing-arm task lamp attached to a slim high wall bracket",
            "stars": "draped strand of warm star-shaped fairy lights",
            "lanterns": "shallow chain of three paper lanterns",
            "neon": "short abstract cyan and blush neon loop",
        },
        "Keep glow close to the fixture and translucent on the surrounding pixels.",
    ),
    "decor": FurnitureSheet(
        (86, 364, 275, 529),
        3,
        {
            "cactus": "short round cactus in a terracotta pot",
            "bonsai": "miniature bonsai in a shallow ceramic pot",
            "plush_fox": "soft amber fox plush toy with embroidered eyes",
            "clock": "round freestanding analog clock with unnumbered ticks",
            "globe": "small Earth globe on a bronze stand",
            "figurines": "cluster of three little original anime figurines on a common plinth",
        },
    ),
    "bed": FurnitureSheet(
        (1090, 652, 1455, 850),
        2,
        {
            "basket": "wide wicker pet basket with a soft liner",
            "cloud": "puffy cloud-shaped pet cushion",
            "moon": "low crescent moon pet bed with a soft glowing edge",
            "tent": "open pet teepee with rolled-back front and a low padded entrance",
        },
        "Keep the front low and the interior open for a pet sprite layered over it.",
    ),
    "seasonal": FurnitureSheet(
        (38, 556, 340, 843),
        3,
        {
            "paper_star": "gold folded paper star propped on a short stand",
            "mandarin_bowl": "shallow ceramic bowl with bright mandarins",
            "wreath": "upright circular evergreen wreath on a low stand",
            "snowman": "small indoor felt snowman decoration",
            "gift_stack": "stack of wrapped New Year gifts with distinct ribbons",
            "illuminated_tree": "compact evergreen with small golden bulbs and original baubles",
        },
    ),
}

_PIECE_BOUNDS: dict[tuple[str, str], Box] = {
    ("seating", "gaming_chair"): (555, 623, 1105, 865),
    ("bed", "tent"): (1090, 595, 1455, 850),
}

FURNITURE_ORDER = (
    "wallpaper",
    "floor",
    "shelf",
    "decor",
    "seasonal",
    "screen",
    "table",
    "seating",
    "bed",
    "light",
)
STAGES = {
    0: "Empty winter clubroom, quiet blue projector glow above plain floorboards, no cast or pets.",
    10: "Enchanted snacks float over a glowing kotatsu. The club gathers to catch them.",
    25: "Pillows and blankets fill the upper area. The cast tries to stay awake.",
    40: "Magical decorations and glitching genre props light the room. The cast reacts.",
    60: "Photographs and warm memories by an empty chair. Only Nani Pix, Hina and Rei appear.",
    80: "The four club members watch a peach sunrise over the snowy rooftop through the windows.",
    100: "The four club members arrange award ribbons around a new trophy cabinet.",
    125: (
        "Show exactly six tiny sleeping club pets once each, all resting side by side on "
        "the high rear counter beneath the projector. Keep every pet above the midpoint. "
        "Do not draw any pets, toys, dishes or cushions down on the expansive empty floor."
    ),
    150: (
        "The completed commemorative room glows at dawn, with ribbons and a small wall of "
        "keepsake photos. The four club members pose together for a photo at the back, "
        "on a raised dais by the screen. Keep their feet and props above the lower two "
        "pet rows, and show empty polished boards throughout the foreground."
    ),
}
_FRIENDS = ("hina", "rei", "souta")
_PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")


def room_path(slot: str, key: str) -> Path:
    """Return a furniture layer's runtime path."""
    return RUNTIME / "rooms" / slot / f"{key}.png"


def furniture_bounds(slot: str, key: str) -> Box:
    """Return the artwork extent for a furniture layer."""
    return _PIECE_BOUNDS.get((slot, key), SHEETS[slot].box)


def _plate_jobs() -> tuple[ImageJob, ...]:
    return tuple(
        ImageJob(
            f"rooms/{slot}/{key}",
            room_path(slot, key),
            f"{_STYLE} {_VIEW} {direction} Paint only the {slot} surface in the requested "
            "material across the whole opaque canvas. No objects, frames, baseboards, trim, "
            "room boundary or foreground. The usable area is the centered 16:9 crop. "
            + (
                "Floor texture should recede gently toward the middle distance."
                if slot == "floor"
                else "Show the wall surface straight on."
            ),
            SIZE,
        )
        for slot, pieces in PLATES.items()
        for key, direction in pieces.items()
    )


def _sheet_job(slot: str, sheet: FurnitureSheet) -> ImageJob:
    subjects = "; ".join(
        f"cell {index}: {prop}" for index, prop in enumerate(sheet.pieces.values(), 1)
    )
    blank = " Leave the last cell entirely empty." if len(sheet.pieces) % sheet.columns else ""
    return ImageJob(
        f"room-sheets/{slot}",
        Path(".ny27-art/room-inputs") / f"{slot}.png",
        f"{_STYLE} Transparent sprite sheet in {sheet.columns} equal columns and two equal rows. "
        "Fill cells in reading order, across the first row then the second. Center one complete "
        "object per cell with wide clear transparent gutters and no cell outlines. Use the same "
        "frontal shallow downward view and upper-left warm lighting for every object. "
        f"{subjects}.{blank} {sheet.direction}",
        SIZE,
    )


def _club_job(stage: int, edit_reference: Path | None = None) -> ImageJob:
    refs: tuple[Path, ...] = ()
    if edit_reference is not None:
        friends = _FRIENDS[:2] if stage == 60 else _FRIENDS
        refs = (
            edit_reference,
            *NANI,
            *(CLUB / friend / "master.png" for friend in friends),
            CLUB / "lineup.png",
        )
    if stage == 125:
        refs += tuple(MASCOT / "companions" / pet / "master.png" for pet in _PETS)
    safe = (
        "Keep the lower 41 percent of the final crop mostly clear for eight participant pets. "
        "Keep the two trophy areas clear with level bases at final x 1130-1240 and 1280-1390, "
        "y 365-490 on a 1600x900 canvas. Paint backgrounds edge to edge, fully opaque. "
        "Compose for a centered 16:9 crop with no border."
    )
    camera = "Match the empty clubroom reference camera, architecture and layout." if stage else ""
    return ImageJob(
        f"clubroom/{stage}",
        club_path(stage),
        f"{_STYLE} {_VIEW} {STAGES[stage]} {camera} {safe}",
        SIZE,
        refs,
    )


def club_path(stage: int) -> Path:
    """Return a clubroom stage's runtime path."""
    return RUNTIME / "clubroom" / f"{stage}.webp"


def room_jobs() -> tuple[ImageJob, ...]:
    """List all room image requests, including grouped furniture input sheets."""
    base = _club_job(0)
    return (
        *_plate_jobs(),
        *(_sheet_job(slot, sheet) for slot, sheet in SHEETS.items()),
        base,
        *(_club_job(stage, candidate_path(base)) for stage in STAGES if stage),
    )


def runtime_paths(job: ImageJob) -> tuple[Path, ...]:
    """List the runtime outputs in source cell order."""
    if job.key.startswith("room-sheets/"):
        slot = job.key.split("/")[1]
        return tuple(room_path(slot, key) for key in SHEETS[slot].pieces)
    return (job.output,)


def request_manifest(jobs: tuple[ImageJob, ...]) -> dict:
    """Describe Platform inputs and the geometry used to export each result."""
    return {
        "canvas": CANVAS,
        "wall_end": WALL_END,
        "room_anchors": ANCHORS,
        "club_pet_anchors": CLUB_PETS,
        "club_trophy_anchors": (ANCHORS["trophy_1"], ANCHORS["trophy_2"]),
        "sheets": {
            f"room-sheets/{slot}": {"columns": sheet.columns, "rows": 2, "bounds": sheet.box}
            for slot, sheet in SHEETS.items()
        },
        "piece_bounds": {f"{slot}/{key}": box for (slot, key), box in _PIECE_BOUNDS.items()},
        "requests": [
            {
                "key": job.key,
                "candidate": candidate_path(job).as_posix(),
                "references": [ref.as_posix() for ref in job.references],
                "outputs": [path.as_posix() for path in runtime_paths(job)],
                **image_fields(job),
            }
            for job in jobs
        ],
    }
