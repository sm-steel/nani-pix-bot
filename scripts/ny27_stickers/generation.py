"""Request selected sticker candidates through the shared NY27 Platform client."""

from importlib import import_module
from pathlib import Path

from .art import source_cutout
from .manifest import MODEL, ROOT, ImageJob, generation_jobs, load_manifest


def _request(job: ImageJob, reference_root: Path) -> bytes:
    try:
        platform = import_module("scripts.ny27_art.platform")
    except ModuleNotFoundError as exc:
        if exc.name != "scripts.ny27_art":
            raise
        raise ValueError("the shared ny27 art platform client is unavailable") from None
    if platform.MODEL != MODEL:
        raise ValueError(f"the shared ny27 art platform client must use {MODEL}")
    request = platform.ImageJob(
        key=Path(job["file"]).stem,
        output=Path(job["file"]),
        prompt=job["prompt"],
        size="1024x1024",
        references=tuple((reference_root / path).resolve() for path in job["references"]),
    )
    return platform.generate(request, ROOT)


def generate_candidates(directory: Path, numbers: list[int], reference_root: Path = ROOT) -> None:
    """Generate only the requested numbers and keep existing candidates intact."""
    stickers = load_manifest()
    selected = [stickers[number - 1] for number in dict.fromkeys(numbers)]
    jobs = generation_jobs(selected, reference_root)["jobs"]
    existing = [job["file"] for job in jobs if (directory / job["file"]).exists()]
    if existing:
        raise ValueError(f"candidate files already exist: {', '.join(existing)}")
    directory.mkdir(parents=True, exist_ok=True)
    for job in jobs:
        data = _request(job, reference_root)
        source_cutout(data, job["file"])
        with (directory / job["file"]).open("xb") as candidate:
            candidate.write(data)
        print(f"saved candidate {job['file']}", flush=True)
