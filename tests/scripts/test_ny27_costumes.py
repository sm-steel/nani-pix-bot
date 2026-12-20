import json
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from scripts.ny27_art import costumes
from scripts.ny27_art.manifest import NANI, ROOT
from scripts.ny27_art.review import candidate_path

_KEYS = (
    "winter_kotatsu",
    "pajama_party",
    "magical_girl",
    "sleepy_cat",
    "detective",
    "mecha_pilot",
    "new_year_idol",
    "festive_kimono",
    "snowboarder",
    "first_sunrise",
)
_POSES = ("cast", "nope", "nani", "win", "oops", "sly")
_MASCOT = Path("src/nani_pix_bot/assets/mascot")


def _candidate(
    bounds: tuple[int, int, int, int] | None = (128, 300, 895, 1259),
    size: tuple[int, int] = (1024, 1536),
) -> bytes:
    image = Image.new("RGBA", size)
    if bounds is not None:
        ImageDraw.Draw(image).rectangle(bounds, fill="#b03080")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_costume_manifest_matches_runtime_catalogue_and_pose_references() -> None:
    jobs = costumes.costume_jobs()
    assert tuple(job.key for job in jobs) == tuple(
        f"costumes/{costume}/{pose}" for costume in _KEYS for pose in _POSES
    )
    assert len({job.prompt for job in jobs}) == 60
    for job in jobs:
        pose = job.output.stem
        assert job.output == _MASCOT / f"{job.key}.png"
        assert job.size == "1024x1536"
        assert job.references[:3] == (*NANI, _MASCOT / f"{pose}.png")
        outfit_reference = () if pose == "cast" else (job.output.with_name("cast.png"),)
        assert job.references[3:] == outfit_reference
        for reference in job.references[:3]:
            with Image.open(ROOT / reference, formats=["PNG"]) as image:
                image.verify()


def test_manifest_cli_reports_platform_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["costumes", "manifest"])
    assert costumes.main() == 0
    entries = json.loads(capsys.readouterr().out)
    assert len(entries) == 60
    assert {job["model"] for job in entries} == {"gpt-image-2.6-sunburst"}
    assert {job["background"] for job in entries} == {"transparent"}
    assert {job["output_format"] for job in entries} == {"png"}
    assert {job["runtime_size"] for job in entries} == {384}
    assert {job["max_runtime_height"] for job in entries} == {480}
    assert entries[0]["candidate"] == ".ny27-art/candidates/costumes/winter_kotatsu/cast.png"


def test_export_scales_before_trimming_and_keeps_side_padding() -> None:
    data = _candidate()
    job = costumes.costume_jobs()[0]
    with Image.open(BytesIO(data)) as original:
        scaled = original.resize((384, 576), Image.Resampling.LANCZOS)
    bounds = scaled.getchannel("A").getbbox()
    assert bounds is not None
    left, top, right, bottom = bounds
    with Image.open(BytesIO(costumes.export_costume_png(job, data))) as runtime:
        assert runtime.format == "PNG"
        assert runtime.mode == "RGBA"
        assert runtime.size == (384, bottom - top)
        assert runtime.getchannel("A").getbbox() == (left, 0, right, bottom - top)
        assert runtime.tobytes() == scaled.crop((0, top, 384, bottom)).tobytes()


def test_export_clears_near_zero_alpha_without_ignoring_clipping() -> None:
    job = costumes.costume_jobs()[0]
    original = _candidate()
    with Image.open(BytesIO(original)) as image:
        image.putpixel((0, 10), (7, 9, 255, 3))
        stream = BytesIO()
        image.save(stream, format="PNG")
        assert costumes.export_costume_png(job, stream.getvalue()) == costumes.export_costume_png(
            job, original
        )
        image.putpixel((0, 10), (7, 9, 255, 4))
        clipped = BytesIO()
        image.save(clipped, format="PNG")
    with pytest.raises(ValueError, match="touching the canvas edge"):
        costumes.export_costume_png(job, clipped.getvalue())


@pytest.mark.parametrize(
    ("bounds", "size", "message"),
    [
        (None, (1024, 1536), "no visible subject"),
        ((0, 100, 500, 1000), (1024, 1536), "touching the canvas edge"),
        ((100, 50, 900, 1460), (1024, 1536), "exceeds 480 px"),
        ((30, 30, 500, 800), (1024, 1024), "requires one 1024x1536 png"),
    ],
)
def test_export_rejects_bad_candidates(
    bounds: tuple[int, int, int, int] | None, size: tuple[int, int], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        costumes.export_costume_png(costumes.costume_jobs()[0], _candidate(bounds, size))


def test_approval_is_non_overwriting_and_loads_through_game_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = costumes.costume_jobs()[0]
    data = _candidate()
    monkeypatch.setattr(costumes, "ROOT", tmp_path)
    monkeypatch.setattr(costumes.mascot, "COSTUME_DIR", tmp_path / _MASCOT / "costumes")
    candidate = tmp_path / candidate_path(job)
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(data)
    monkeypatch.setattr(sys, "argv", ["costumes", "approve", job.key])

    assert costumes.main() == 0
    assert costumes.main() == 1
    assert (tmp_path / job.output).read_bytes() == costumes.export_costume_png(job, data)

    backdrop = tmp_path / "backdrop.png"
    size = (960, 540)
    Image.new("RGB", size).save(backdrop)
    output = tmp_path / "preview.png"
    monkeypatch.setattr(sys, "argv", ["costumes", "preview", job.key, str(backdrop), str(output)])
    try:
        assert costumes.main() == 0
        with Image.open(output) as image:
            assert image.size == size
            assert image.getbbox() is not None
            assert image.getpixel((0, 0)) == (0, 0, 0)
    finally:
        costumes.mascot.sized.cache_clear()
        costumes.mascot._source.cache_clear()


def test_verify_accounts_for_missing_invalid_and_complete_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    jobs = costumes.costume_jobs()
    data = costumes.export_costume_png(jobs[0], _candidate())
    monkeypatch.setattr(costumes, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["costumes", "verify"])
    for job in jobs[1:]:
        target = tmp_path / job.output
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    invalid = tmp_path / jobs[-1].output
    Image.new("RGB", (384, 384)).save(invalid)
    assert costumes.main() == 1
    problems = capsys.readouterr().err.splitlines()
    assert len(problems) == 2
    assert problems[0].startswith(jobs[0].key)
    assert problems[1].startswith(jobs[-1].key)

    (tmp_path / jobs[0].output).write_bytes(data)
    invalid.write_bytes(data)
    assert costumes.main() == 0
    assert capsys.readouterr().out.strip() == "verified 60 costume poses"


def test_contact_sheet_renders_base_and_pending_at_the_same_scale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = costumes.costume_jobs()[0]
    data = _candidate()
    runtime = costumes.export_costume_png(job, data)
    monkeypatch.setattr(costumes, "ROOT", tmp_path)
    (tmp_path / _MASCOT).mkdir(parents=True)
    for pose in _POSES:
        (tmp_path / _MASCOT / f"{pose}.png").write_bytes(runtime)
    pending = tmp_path / candidate_path(job)
    pending.parent.mkdir(parents=True)
    pending.write_bytes(data)
    output = tmp_path / "costumes.png"
    monkeypatch.setattr(sys, "argv", ["costumes", "sheet", str(output)])

    assert costumes.main() == 0
    with Image.open(output) as sheet:
        assert sheet.size == (840, 2200)
        assert sheet.crop((0, 60, 140, 200)).tobytes() == sheet.crop((0, 260, 140, 400)).tobytes()
        assert sheet.getpixel((70, 170)) == (176, 48, 128, 255)
        assert sheet.getpixel((210, 370)) == (37, 33, 61, 255)
