"""Run the offline New Year prop manifest and review commands."""

import argparse
import json
from pathlib import Path

from PIL import Image
from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.review import candidate_path, contact_sheet

from scripts.ny27_art.props import accessory_targets, object_batches, props_jobs
from scripts.ny27_art.props_export import (
    accessory_contact,
    export_approved,
    numbered_ornament,
    request_manifest,
)
from scripts.ny27_art.props_sheets import persist_crops

_REVIEW = Path(".ny27-art") / "props-review"


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="Print all source and sheet requests.")
    crop = commands.add_parser("crop", help="Validate and stage all crops from a source sheet.")
    crop.add_argument("batch", choices=object_batches())
    crop.add_argument("source", type=Path)
    for command in ("review", "approve", "fit"):
        child = commands.add_parser(command)
        child.add_argument("selection")
        if command in {"approve", "fit"}:
            child.add_argument("--anchor", type=int, nargs=2, metavar=("X", "Y"))
        if command == "fit":
            child.add_argument("--poses-root", type=Path, default=Path.cwd())
    ornament = commands.add_parser("ornament")
    ornament.add_argument("serial", type=int)
    return parser.parse_args()


def _selection(name: str) -> tuple[ImageJob, ...]:
    batch = object_batches().get(name)
    if batch is not None:
        return batch
    for job in props_jobs():
        if job.key == name:
            return (job,)
    raise ValueError(f"{name} is not a prop key or batch")


def _save_review(root: Path, name: str, image: Image.Image) -> None:
    path = root / _REVIEW / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    print(path.relative_to(root).as_posix())


def _fit(root: Path, selection: str, anchor: tuple[int, int] | None, poses_root: Path) -> None:
    if selection not in accessory_targets():
        raise ValueError(f"{selection} is not an accessory key")
    job = _selection(selection)[0]
    data = (root / candidate_path(job)).read_bytes()
    _save_review(root, f"fit/{selection}", accessory_contact(poses_root, job, data, anchor))


def main() -> None:
    """Run a prop manifest, validation or export command from the project root."""
    args = _parse()
    root = Path.cwd()
    anchor = None if getattr(args, "anchor", None) is None else (args.anchor[0], args.anchor[1])
    match args.command:
        case "manifest":
            print(json.dumps(request_manifest(), indent=2))
        case "crop":
            persist_crops(root, args.batch, args.source.read_bytes())
        case "review":
            _save_review(root, args.selection, contact_sheet(_selection(args.selection), root))
        case "approve":
            export_approved(root, _selection(args.selection), anchor)
        case "fit":
            _fit(root, args.selection, anchor, args.poses_root)
        case "ornament":
            _save_review(root, f"ornament-{args.serial}", numbered_ornament(root, args.serial))


if __name__ == "__main__":
    main()
