"""Request one New Year prop candidate from OpenAI Platform."""

import argparse
import sys
from pathlib import Path

from scripts.ny27_art.manifest import ImageJob
from scripts.ny27_art.platform import generate
from scripts.ny27_art.review import candidate_path, save_new, validated_png

from scripts.ny27_art.props import object_batches, props_jobs
from scripts.ny27_art.props_alpha import clear_alpha_noise
from scripts.ny27_art.props_sheets import sheet_request


def _request(job: ImageJob, root: Path, references: Path) -> Path:
    candidate = root / candidate_path(job)
    if candidate.exists() or (root / job.output).exists():
        raise ValueError(f"{job.key} already has an image")
    for path in job.references:
        if not (references / path).is_file():
            raise ValueError(f"{job.key} requires {path.as_posix()}")
    original = generate(job, references)
    try:
        data = clear_alpha_noise(original)
        validated_png(job, data)
    except (OSError, ValueError):
        save_new(root / ".ny27-art" / "rejected" / f"{job.key}.png", original)
        raise
    save_new(candidate, data)
    return candidate.relative_to(root)


def main() -> int:
    """Generate a named individual or sprite sheet without exporting it to runtime."""
    jobs = {job.key: job for job in props_jobs()}
    jobs.update((job.key, job) for job in map(sheet_request, object_batches()))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", choices=jobs, metavar="KEY")
    parser.add_argument("--references-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        print(_request(jobs[args.key], Path.cwd(), args.references_root).as_posix())
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
