"""Run the offline review and Platform generation workflow."""

import argparse
import json
import sys

from .manifest import ROOT, ImageJob, club_jobs
from .platform import generate, image_fields
from .review import candidate_path, contact_sheet, save_new, validated_png


def _generate(job: ImageJob) -> None:
    pending = ROOT / candidate_path(job)
    if pending.exists() or (ROOT / job.output).exists():
        raise ValueError(f"{job.key} already has an image")
    for reference in job.references:
        if not (ROOT / reference).is_file():
            raise ValueError(f"{job.key} requires {reference.as_posix()}")
    data = generate(job, ROOT)
    validated_png(job, data)
    save_new(pending, data)
    print(pending.relative_to(ROOT).as_posix())


def _approve(job: ImageJob) -> None:
    data = (ROOT / candidate_path(job)).read_bytes()
    validated_png(job, data)
    save_new(ROOT / job.output, data)
    print(job.output.as_posix())


def _request_manifest(jobs: tuple[ImageJob, ...]) -> None:
    entries = [
        {
            "key": job.key,
            "output": job.output.as_posix(),
            "references": [path.as_posix() for path in job.references],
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


def main() -> int:
    """Run one command, with live generation limited to a named asset."""
    jobs = club_jobs()
    by_key = {job.key: job for job in jobs}
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "sheet"):
        commands.add_parser(name)
    for name in ("generate", "approve"):
        commands.add_parser(name).add_argument("key", choices=by_key)
    args = parser.parse_args()

    try:
        match args.command:
            case "manifest":
                _request_manifest(jobs)
            case "sheet":
                _sheet(jobs)
            case "generate":
                _generate(by_key[args.key])
            case "approve":
                _approve(by_key[args.key])
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
