"""List illustration requests, review PNG candidates, and export approved art offline."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

from .illustration_export import export_approved, review_sheet, save_reviewed
from .illustration_manifest import GRADE_CLEAR, Illustration, illustration_jobs
from .manifest import ROOT
from .platform import image_fields
from .review import candidate_path


def _entry(spec: Illustration) -> dict:
    job = spec.job
    fields = image_fields(job)
    fields["background"] = "transparent" if spec.alpha else "opaque"
    outputs = [job.output.as_posix()]
    if spec.framed_output is not None:
        outputs.append(spec.framed_output.as_posix())
    return {
        "key": job.key,
        "group": spec.group,
        "references": [path.as_posix() for path in job.references],
        "candidate": candidate_path(job).as_posix(),
        "outputs": outputs,
        "dimensions": spec.dimensions,
        "clear_area": GRADE_CLEAR if spec.alpha and job.runtime_size is None else None,
        "signature": spec.signature,
        **fields,
    }


def _check_references(specs: tuple[Illustration, ...], root: Path) -> None:
    references = sorted({path for spec in specs for path in spec.job.references})
    missing = [path.as_posix() for path in references if not (root / path).is_file()]
    if missing:
        raise ValueError(f"missing references: {', '.join(missing)}")
    for path in references:
        try:
            with Image.open(root / path, formats=["PNG"]) as image:
                image.verify()
        except (OSError, SyntaxError) as exc:
            raise ValueError(f"invalid reference png {path.as_posix()}") from exc


def _parser(groups: tuple[str, ...]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "check-references", "sheet"):
        command = commands.add_parser(name)
        command.add_argument("group", choices=groups, nargs="?", default="all")
    commands.add_parser("approve").add_argument("key", metavar="KEY")
    return parser


def _sheet(specs: tuple[Illustration, ...], group: str) -> Path:
    path = Path(".ny27-art") / f"illustrations-{group.replace('/', '-')}-contact.png"
    data = BytesIO()
    review_sheet(specs, ROOT).save(data, format="PNG")
    save_reviewed(ROOT / path, data.getvalue())
    return path


def main(argv: list[str] | None = None) -> int:
    """Run one offline illustration workflow command."""
    jobs = illustration_jobs()
    groups = ("all", *dict.fromkeys(spec.group for spec in jobs))
    args = _parser(groups).parse_args(argv)
    try:
        if args.command == "approve":
            by_key = {spec.job.key: spec for spec in jobs}
            if args.key not in by_key:
                raise ValueError(f"unknown illustration key {args.key}")
            for path in export_approved(by_key[args.key], ROOT):
                print(path.as_posix())
            return 0
        selected = tuple(spec for spec in jobs if args.group in {"all", spec.group})
        if args.command == "manifest":
            print(json.dumps([_entry(spec) for spec in selected], indent=2))
        elif args.command == "check-references":
            _check_references(selected, ROOT)
            print(f"references verified for {len(selected)} requests")
        else:
            print(_sheet(selected, args.group).as_posix())
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
