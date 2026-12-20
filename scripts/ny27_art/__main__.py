"""Run the offline review and Platform generation workflow."""

import argparse
import json
import sys

from .companions import companion_jobs
from .manifest import ROOT, ImageJob, club_jobs
from .platform import generate, image_fields
from .registration import clean_alpha, export_png
from .review import candidate_path, contact_sheet, save_new, validated_png


def _generate(job: ImageJob) -> None:
    pending = ROOT / candidate_path(job)
    if pending.exists() or (ROOT / job.output).exists():
        raise ValueError(f"{job.key} already has an image")
    for reference in job.references:
        if not (ROOT / reference).is_file():
            raise ValueError(f"{job.key} requires {reference.as_posix()}")
    data = generate(job, ROOT)
    save_new(pending, data)
    validated_png(job, clean_alpha(data))
    print(pending.relative_to(ROOT).as_posix())


def _approve(job: ImageJob, anchor: tuple[int, int] | None = None, scale: float = 1.0) -> None:
    data = clean_alpha((ROOT / candidate_path(job)).read_bytes())
    save_new(ROOT / job.output, export_png(job, data, anchor, scale))
    print(job.output.as_posix())


def _request_manifest(jobs: tuple[ImageJob, ...]) -> None:
    entries = [
        {
            "key": job.key,
            "output": job.output.as_posix(),
            "references": [path.as_posix() for path in job.references],
            "runtime_size": job.runtime_size,
            "accessory_pivot": job.accessory_pivot,
            **image_fields(job),
        }
        for job in jobs
    ]
    print(json.dumps(entries, indent=2))


def _sheet(jobs: tuple[ImageJob, ...]) -> None:
    path = ROOT / ".ny27-art" / f"{jobs[0].key.split('/')[0]}-contact.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    contact_sheet(jobs, ROOT).save(path)
    print(path.relative_to(ROOT).as_posix())


def _parse(
    groups: dict[str, tuple[ImageJob, ...]], by_key: dict[str, ImageJob]
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "sheet"):
        commands.add_parser(name).add_argument("group", choices=groups, nargs="?", default="club")
    commands.add_parser("generate").add_argument("key", choices=by_key, metavar="KEY")
    approval = commands.add_parser("approve")
    approval.add_argument("key", choices=by_key, metavar="KEY")
    approval.add_argument("--anchor", type=int, nargs=2, metavar=("X", "Y"))
    approval.add_argument("--scale", type=float, default=1.0)
    return parser.parse_args()


def main() -> int:
    """Run one command, with live generation limited to a named asset."""
    groups = {"club": club_jobs(), "companions": companion_jobs()}
    by_key = {job.key: job for jobs in groups.values() for job in jobs}
    args = _parse(groups, by_key)

    try:
        match args.command:
            case "manifest":
                _request_manifest(groups[args.group])
            case "sheet":
                _sheet(groups[args.group])
            case "generate":
                _generate(by_key[args.key])
            case "approve":
                anchor = tuple(args.anchor) if args.anchor is not None else None
                _approve(by_key[args.key], anchor, args.scale)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
