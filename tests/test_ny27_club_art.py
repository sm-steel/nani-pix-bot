"""Verify the club art workflow without credentials or network access."""

import base64
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageDraw

from scripts.ny27_art import __main__ as workflow
from scripts.ny27_art import platform
from scripts.ny27_art.manifest import CLUB, MODEL, NANI, ImageJob, club_jobs
from scripts.ny27_art.registration import clean_alpha
from scripts.ny27_art.review import candidate_path, contact_sheet, validated_png


def _png(size: tuple[int, int], opaque: bool = False) -> bytes:
    image = Image.new("RGBA", size, "#ff0088" if opaque else None)
    if not opaque:
        ImageDraw.Draw(image).rectangle((25, 30, 200, 220), fill="#ff0088")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_club_asset_contract():
    jobs = club_jobs()
    assert len({job.output for job in jobs}) == 13
    masters = tuple(CLUB / key / "master.png" for key in ("hina", "rei", "souta"))
    assert tuple(job.output for job in jobs[:3]) == masters
    assert all(not job.references for job in jobs[:3])
    assert all(job.references == (job.output.with_name("master.png"),) for job in jobs[3:-1])
    assert jobs[-1].output == CLUB / "lineup.png"
    assert jobs[-1].references == (*NANI, *masters)
    assert all((workflow.ROOT / path).is_file() for path in NANI)
    moods = ("joy", "confusion", "frustration", "affection", "fatigue", "surprise", "sadness")
    for job in (job for job in jobs if job.output.stem == "expressions"):
        assert all(mood in job.prompt for mood in moods)


@pytest.mark.parametrize("opacity", [5, 6, 255])
def test_export_removes_only_faint_border_noise(opacity):
    job = ImageJob("club/test", Path("test.png"), "original art", "256x256")
    with Image.open(BytesIO(_png((256, 256)))) as source:
        source.putpixel((0, 10), (40, 50, 60, opacity))
        source.putpixel((1, 10), (40, 50, 60, 4))
        stream = BytesIO()
        source.save(stream, format="PNG")
    original = stream.getvalue()
    with pytest.raises(ValueError, match="touching"):
        validated_png(job, original)
    if opacity > 5:
        assert clean_alpha(original) == original
    else:
        result = validated_png(job, clean_alpha(original))
        assert result.getpixel((1, 10)) == (40, 50, 60, 4)


def test_generate_requires_approved_reference(tmp_path, monkeypatch):
    job = club_jobs()[3]
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    candidate = tmp_path / candidate_path(club_jobs()[0])
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(_png((1024, 1536)))

    with pytest.raises(ValueError, match=r"requires .*master\.png"):
        workflow._generate(job)


def test_generate_retains_candidate_on_review_failure(tmp_path, monkeypatch):
    job = club_jobs()[0]
    original = _png((1024, 1536), opaque=True)
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "generate", lambda *_: original)

    with pytest.raises(ValueError, match="touching the canvas edge"):
        workflow._generate(job)

    assert (tmp_path / candidate_path(job)).read_bytes() == original
    with pytest.raises(ValueError, match="already has an image"):
        workflow._generate(job)


def test_mocked_reference_generation_uses_platform_and_every_input(tmp_path, monkeypatch):
    job = club_jobs()[-1]
    expected = _png((1536, 1024))
    for index, reference in enumerate(job.references):
        path = tmp_path / reference
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"reference {index}".encode())

    def handle(request):
        assert str(request.url) == "https://api.openai.com/v1/images/edits"
        assert request.headers["authorization"] == "Bearer test-only"
        assert MODEL.encode() in request.content
        assert request.content.count(b'name="image[]"') == 5
        for index in range(5):
            assert f"reference {index}".encode() in request.content
        payload = base64.b64encode(expected).decode()
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    client = httpx.Client(transport=httpx.MockTransport(handle))
    client.headers["authorization"] = "Bearer test-only"
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(platform.httpx, "Client", lambda **_: client)
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    workflow._generate(job)
    assert not (tmp_path / job.output).exists()
    workflow._approve(job)
    assert (tmp_path / job.output).read_bytes() == expected


def test_api_error_reports_code_without_echoing_body(monkeypatch, tmp_path):
    def handle(request):
        assert request.url.path == "/v1/images/generations"
        assert MODEL.encode() in request.content
        error = {"code": "model_not_found", "message": "test-only"}
        return httpx.Response(403, json={"error": error})

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(platform.httpx, "Client", lambda **_: client)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    with pytest.raises(ValueError, match=r"HTTP 403 \(model_not_found\)$"):
        platform.generate(club_jobs()[0], tmp_path)


def test_review_rejects_opaque_and_reports_missing_tiles(tmp_path):
    job = ImageJob("club/test", Path("test.png"), "original art", "256x256")
    with pytest.raises(ValueError, match="touching the canvas edge"):
        validated_png(job, _png((256, 256), opaque=True))
    sheet = contact_sheet((job,), tmp_path)
    assert sheet.size == (800, 124)


def test_review_removes_faint_canvas_edge_noise(tmp_path):
    job = ImageJob("club/test", Path("test.png"), "original art", "256x256")
    with Image.open(BytesIO(_png((256, 256)))) as original:
        original.putpixel((0, 0), (128, 128, 128, 5))
        candidate = tmp_path / "candidate.png"
        original.save(candidate)
    cleaned = validated_png(job, clean_alpha(candidate.read_bytes()))
    assert cleaned.getchannel("A").getpixel((0, 0)) == 0
    assert cleaned.getpixel((50, 50)) == (255, 0, 136, 255)
