"""Prepare and review the One More Episode mascot costumes."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from nani_pix_bot.services import mascot

from .manifest import NANI, ROOT, ImageJob
from .platform import generate, image_fields
from .review import candidate_path, save_new

_MASCOT = Path("src/nani_pix_bot/assets/mascot")
_WIDTH = mascot.SOURCE_WIDTH
_MAX_HEIGHT = 480
_SIZE = "1024x1536"
_ALPHA_LEVELS = (0, 0, 0, 0, *range(4, 256))

_OUTFITS = {
    "winter_kotatsu": (
        "Winter Kotatsu. Indigo quilted hanten with amber sash, ivory rib-knit shirt, "
        "navy leggings and amber-lined slippers. Floppy navy mage hat with a cream fleece "
        "cuff and a cyan diamond pin. Keep her blue diamond wand. Warm kotatsu palette "
        "with no furniture."
    ),
    "pajama_party": (
        "Pajama Party. Midnight-blue button-up pajamas and loose trousers with ivory piping "
        "and tiny peach moons, floppy matching nightcap with a peach pom-pom, pale blue "
        "slippers. Keep her blue diamond wand."
    ),
    "magical_girl": (
        "Magical Girl. Ivory sailor collar, peach-pink bow with cyan diamond clasp, "
        "layered lavender skirt, short white gloves, lavender boots and a crescent-shaped "
        "hair clip. Her short wand has a blue diamond framed by a silver star."
    ),
    "sleepy_cat": (
        "Sleepy Cat. Charcoal fleece onesie with indigo cuffs and lilac paw pads on "
        "her slippers, open cat-ear hood, gold bell at the collar and one short "
        "soft fabric tail. Keep her blue diamond wand and the reference expression."
    ),
    "detective": (
        "Detective. Warm tan houndstooth capelet and matching deerstalker, indigo skirt, "
        "dark tights, brown boots and a cyan diamond clasp. Keep her blue diamond wand, "
        "with a dark walnut handle and slim brass collar."
    ),
    "mecha_pilot": (
        "Mecha Pilot. Indigo flight suit with ivory chest panels, amber harness and "
        "cyan-lit wrist cuffs, cyan-edged boots and a raised translucent visor, "
        "her face and ahoge uncovered. Use a short navy controller wand with blue diamond tip."
    ),
    "new_year_idol": (
        "New Year Idol. Indigo satin jacket with ivory lapels and amber star buttons, "
        "peach pleated skirt, ivory ankle boots and an amber star hair clip. "
        "Use a short microphone wand with a faceted blue diamond head."
    ),
    "festive_kimono": (
        "Festive Kimono. Crimson furisode with small ivory plum blossoms at sleeve ends "
        "and hem, amber obi with a cyan diamond ornament, white tabi and dark zori, "
        "one plum blossom hairpin. Keep her blue diamond wand and her hands visible."
    ),
    "snowboarder": (
        "Snowboarder. Indigo insulated jacket with cyan yoke and amber zipper, ivory snow "
        "pants, dark navy snow boots and raised amber goggles over a fitted navy cap. "
        "Keep her blue diamond wand. No snowboard or scenery."
    ),
    "first_sunrise": (
        "First Sunrise. Peach-to-ivory capelet with an amber sun clasp, indigo tunic "
        "and skirt, navy boots and a peach sunburst hair clip. Her blue diamond wand "
        "has a narrow golden halo around the crystal."
    ),
}

_GESTURES = {
    mascot.Pose.CAST: "Wink, extend the casting palm with cyan and magenta pixels, lower the wand.",
    mascot.Pose.NOPE: "Use the teasing expression and show the single pixel cross from the pose.",
    mascot.Pose.NANI: "Use the startled expression, hand placement and wand angle from the pose.",
    mascot.Pose.WIN: "Use the joyful cheer with the arms and wand raised as in the pose.",
    mascot.Pose.OOPS: "Use the sheepish expression, small gesture and wand angle from the pose.",
    mascot.Pose.SLY: "Smirk and toss the pixel crown with the same hand as in the pose.",
}

_DIRECTION = (
    "Draw a solo full-body Nani Pix game sprite in the crisp outlined chibi anime style "
    "of input image 3. Use inputs 1 and 2 for identity. Keep the electric-blue hair with "
    "cyan pixel tips, ahoge, magenta eyes with square catchlights and original proportions. "
    "Match input 3's silhouette, face scale, head placement relative to the body, camera, "
    "handedness and foot position. Replace the outfit only and preserve the pose's props. "
    "Keep the same character pixel scale as input 3 when both canvases have equal width. "
    "On the 1024 by 1536 canvas, leave at least 48 empty pixels on each side and at "
    "least 180 empty pixels at the top and bottom. Give the figure a thin clean white "
    "contour for phone readability. If the pose includes magic, draw it as individual "
    "hard-edged colored squares. Outside the figure's contour and the squares, every pixel "
    "must have zero alpha. No matte, gradient, glow, bloom, halo, shadows, background "
    "objects, extra characters or pets, text or logo."
)


def costume_jobs() -> tuple[ImageJob, ...]:
    """Return all sixty costume and pose requests in review order."""
    return tuple(
        _costume_job(costume, outfit, pose, gesture)
        for costume, outfit in _OUTFITS.items()
        for pose, gesture in _GESTURES.items()
    )


def _costume_job(costume: str, outfit: str, pose: mascot.Pose, gesture: str) -> ImageJob:
    key = f"costumes/{costume}/{pose.value}"
    output = _MASCOT / f"{key}.png"
    references = (*NANI, _MASCOT / f"{pose.value}.png")
    prompt = f"{_DIRECTION} {outfit} {gesture}"
    if pose is not mascot.Pose.CAST:
        references = (*references, output.with_name("cast.png"))
        prompt += " Match the outfit colors, materials, trim and accessories of input 4."
    return ImageJob(key, output, prompt, _SIZE, references)


def _trim(image: Image.Image, key: str) -> Image.Image:
    bounds = image.getchannel("A").getbbox()
    if bounds is None:
        raise ValueError(f"{key} has no visible pixels at runtime size")
    _, top, _, bottom = bounds
    if bottom - top > _MAX_HEIGHT:
        raise ValueError(f"{key} exceeds {_MAX_HEIGHT} px after uniform scaling")
    return image.crop((0, top, image.width, bottom))


def export_costume_png(job: ImageJob, data: bytes) -> bytes:
    """Clear near-zero alpha, resize the full canvas, and trim transparent rows."""
    image = _source_image(job, data)
    height = image.height * _WIDTH // image.width
    trimmed = _trim(image.resize((_WIDTH, height), Image.Resampling.LANCZOS), job.key)
    return _png(trimmed)


def _source_image(job: ImageJob, data: bytes) -> Image.Image:
    expected = tuple(map(int, job.size.split("x")))
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if source.size != expected or getattr(source, "is_animated", False):
            raise ValueError(f"{job.key} requires one {job.size} png")
        image = source.convert("RGBA")
    alpha = image.getchannel("A").point(_ALPHA_LEVELS)
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError(f"{job.key} has no visible subject")
    left, top, right, bottom = bounds
    if min(left, top, image.width - right, image.height - bottom) < 1:
        raise ValueError(f"{job.key} has artwork touching the canvas edge")
    image.putalpha(alpha)
    return image


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def _runtime_image(path: Path) -> Image.Image:
    with Image.open(path, formats=["PNG"]) as image:
        if image.mode != "RGBA" or image.width != _WIDTH or getattr(image, "is_animated", False):
            raise ValueError(f"{path.name} requires one {_WIDTH} px wide rgba png")
        trimmed = _trim(image, path.name)
        if trimmed.size != image.size:
            raise ValueError(f"{path.name} has untrimmed transparent rows")
        return trimmed


def _manifest(jobs: tuple[ImageJob, ...]) -> None:
    entries = [
        {
            "key": job.key,
            "output": job.output.as_posix(),
            "candidate": candidate_path(job).as_posix(),
            "references": [path.as_posix() for path in job.references],
            "runtime_size": _WIDTH,
            "max_runtime_height": _MAX_HEIGHT,
            **image_fields(job),
        }
        for job in jobs
    ]
    print(json.dumps(entries, indent=2))


def _generate(job: ImageJob) -> None:
    pending = ROOT / candidate_path(job)
    if pending.exists() or (ROOT / job.output).exists():
        raise ValueError(f"{job.key} already has an image")
    for path in job.references:
        with Image.open(ROOT / path, formats=["PNG"]) as reference:
            reference.load()
    data = generate(job, ROOT)
    save_new(pending, data)
    export_costume_png(job, data)
    print(pending.relative_to(ROOT).as_posix())


def _approve(job: ImageJob) -> None:
    data = (ROOT / candidate_path(job)).read_bytes()
    save_new(ROOT / job.output, export_costume_png(job, data))
    print(job.output.as_posix())


def _verify(jobs: tuple[ImageJob, ...]) -> int:
    issues = []
    for job in jobs:
        try:
            _runtime_image(ROOT / job.output)
        except (OSError, ValueError) as exc:
            issues.append(f"{job.key} ({exc})")
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    print(f"verified {len(jobs)} costume poses")
    return 0


def _sheet_image(job: ImageJob) -> tuple[str, Image.Image | None]:
    approved, pending = ROOT / job.output, ROOT / candidate_path(job)
    if approved.is_file():
        return "approved", _runtime_image(approved)
    if pending.is_file():
        with Image.open(BytesIO(export_costume_png(job, pending.read_bytes()))) as image:
            return "candidate", image.copy()
    return "missing", None


def _tile(
    sheet: Image.Image, origin: tuple[int, int], label: str, image: Image.Image | None
) -> None:
    x, y = origin
    ImageDraw.Draw(sheet).text((x + 3, y + 3), label, fill="#ffffff")
    if image is not None:
        thumb = image.resize((image.width // 3, image.height // 3), Image.Resampling.LANCZOS)
        sheet.alpha_composite(thumb, (x + 6, y + 196 - thumb.height))


def _sheet(jobs: tuple[ImageJob, ...], output: Path) -> None:
    poses = tuple(_GESTURES)
    cell_width, cell_height = 140, 200
    size = (cell_width * len(poses), cell_height * (1 + len(_OUTFITS)))
    sheet = Image.new("RGBA", size, "#25213d")
    for column, pose in enumerate(poses):
        x = column * cell_width
        image = _runtime_image(ROOT / _MASCOT / f"{pose.value}.png")
        _tile(sheet, (x, 0), f"base / {pose.value}", image)
    for index, job in enumerate(jobs):
        row, column = divmod(index, len(poses))
        costume = job.output.parent.name
        status, image = _sheet_image(job)
        _tile(sheet, (column * cell_width, (row + 1) * cell_height), f"{costume}\n{status}", image)
    save_new(output, _png(sheet))


def _preview(job: ImageJob, backdrop: Path, output: Path) -> None:
    _runtime_image(ROOT / job.output)
    pose = mascot.Pose(job.output.stem)
    with Image.open(backdrop) as image:
        preview = mascot.compose(image, pose, job.output.parent.name)
    save_new(output, _png(preview))


def _parse(by_key: dict[str, ImageJob]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="print the exact Platform requests")
    commands.add_parser("verify", help="check the completed set of runtime files")
    commands.add_parser("sheet", help="compare poses and candidates at a fixed scale").add_argument(
        "output", type=Path
    )
    commands.add_parser("generate", help="send one approved Platform request").add_argument(
        "key", choices=by_key, metavar="KEY"
    )
    commands.add_parser("approve", help="export a reviewed candidate").add_argument(
        "key", choices=by_key, metavar="KEY"
    )
    preview = commands.add_parser("preview", help="use a game screenshot to review placement")
    preview.add_argument("key", choices=by_key, metavar="KEY")
    preview.add_argument("backdrop", type=Path)
    preview.add_argument("output", type=Path)
    return parser.parse_args()


def main() -> int:
    """Run the local costume workflow or generate one named candidate."""
    jobs = costume_jobs()
    by_key = {job.key: job for job in jobs}
    args = _parse(by_key)
    try:
        match args.command:
            case "manifest":
                _manifest(jobs)
            case "generate":
                _generate(by_key[args.key])
            case "approve":
                _approve(by_key[args.key])
            case "verify":
                return _verify(jobs)
            case "sheet":
                _sheet(jobs, args.output)
            case "preview":
                _preview(by_key[args.key], args.backdrop, args.output)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
