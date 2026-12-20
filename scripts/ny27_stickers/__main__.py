"""Command-line entry point for offline production and read-only inventory."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from PIL import Image

from .art import finish_cutout, read_batch, validate_batch
from .delivery import contact_sheet, owner_package, review_sheet
from .generation import generate_candidates
from .inventory import inspect_pack
from .manifest import FILES, NUMBERS, ROOT, generation_jobs, load_manifest


def _export(cutouts: Path, directory: Path, numbers: list[int] | None) -> None:
    names = FILES if numbers is None else tuple(FILES[number - 1] for number in numbers)
    files = {name: finish_cutout(cutouts / Path(name).with_suffix(".png").name) for name in names}
    validate_batch(files, partial=numbers is not None)
    (directory / "stickers").mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (directory / name).write_bytes(data)


def _jobs(args: argparse.Namespace) -> int:
    args.output.write_text(
        json.dumps(generation_jobs(load_manifest()), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


def _inventory(args: argparse.Namespace) -> int:
    images = validate_batch(read_batch(args.batch)) if args.batch else {}
    previews: dict[int, Image.Image] = {}
    report, ready = asyncio.run(inspect_pack(load_manifest(), images, previews))
    encoded = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    if args.existing_sheet:
        args.existing_sheet.write_bytes(
            review_sheet([(f"Pack #{position:02}", image) for position, image in previews.items()])
        )
    return 0 if ready else 1


def _run(args: argparse.Namespace) -> int:
    match args.command:
        case "jobs":
            return _jobs(args)
        case "inventory":
            return _inventory(args)
        case "generate":
            generate_candidates(args.candidates, args.numbers, args.reference_root)
        case "export":
            _export(args.cutouts, args.batch, args.numbers)
        case "validate":
            images = validate_batch(read_batch(args.batch))
            print(f"validated {len(images)} stickers")
        case "sheet":
            images = validate_batch(read_batch(args.batch), partial=args.partial)
            stickers = [sticker for sticker in load_manifest() if sticker["file"] in images]
            args.output.write_bytes(contact_sheet(stickers, images))
        case "package":
            args.output.write_bytes(owner_package(args.batch, load_manifest()))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare the NY27 Nani Pix sticker batch.")
    commands = parser.add_subparsers(dest="command", required=True)
    jobs = commands.add_parser("jobs", help="write reference-bound prompts after cast approval")
    jobs.add_argument("output", type=Path)
    inventory = commands.add_parser("inventory", help="inspect the existing Telegram pack")
    inventory.add_argument("--batch", type=Path)
    inventory.add_argument("--output", type=Path)
    inventory.add_argument("--existing-sheet", type=Path)
    generate = commands.add_parser("generate", help="request selected referenced PNG candidates")
    generate.add_argument("candidates", type=Path)
    generate.add_argument("numbers", nargs="+", type=int, choices=NUMBERS)
    generate.add_argument("--reference-root", type=Path, default=ROOT)
    export = commands.add_parser("export", help="finish approved transparent PNG cutouts")
    export.add_argument("cutouts", type=Path)
    export.add_argument("batch", type=Path)
    export.add_argument("--numbers", nargs="+", type=int, choices=NUMBERS)
    commands.add_parser("validate", help="check the numbered WebP files").add_argument(
        "batch", type=Path
    )
    for name, help_text in (
        ("sheet", "render a numbered review sheet"),
        ("package", "build the owner ZIP"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("batch", type=Path)
        command.add_argument("output", type=Path)
        if name == "sheet":
            command.add_argument("--partial", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one operation and report invalid inputs without a traceback."""
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
