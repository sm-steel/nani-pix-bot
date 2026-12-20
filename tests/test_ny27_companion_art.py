"""Verify companion variants, transparent exports and accessory registration."""

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from scripts.ny27_art.companions import ACCESSORY_PIVOT, RUNTIME, SOURCE, companion_jobs
from scripts.ny27_art.registration import export_png

_KEYS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")
_POSES = (
    "idle",
    "happy",
    "sleeping",
    "excited",
    "confused",
    "sad",
    "celebrating",
    "special",
    "bond",
    "portrait",
)


def _candidate() -> bytes:
    image = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(image)
    draw.rectangle((390, 280, 620, 700), fill="magenta")
    draw.rectangle((420, 312, 444, 336), fill="blue")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_companion_outputs_and_reference_dependencies():
    jobs = companion_jobs()
    masters = tuple(SOURCE / key / "master.png" for key in _KEYS)
    assert tuple(job.output for job in jobs[:6]) == masters
    assert all(not job.references for job in jobs[:6])
    assert tuple(job.output for job in jobs[6:]) == tuple(
        RUNTIME / key / f"{pose}.png" for key in _KEYS for pose in _POSES
    )
    for job in jobs[6:]:
        assert job.references == (SOURCE / job.output.parent.name / "master.png",)
        assert job.runtime_size == 512
        assert job.accessory_pivot == (None if job.output.stem == "portrait" else ACCESSORY_PIVOT)


def test_registered_pose_preserves_alpha_and_positions_crown():
    job = companion_jobs()[6]
    with Image.open(BytesIO(export_png(job, _candidate(), (432, 324)))) as result:
        assert result.mode == "RGBA"
        assert result.size == (512, 512)
        assert result.getpixel((0, 0)) == (0, 0, 0, 0)
        assert result.getpixel(ACCESSORY_PIVOT) == (0, 0, 255, 255)


@pytest.mark.parametrize(
    ("anchor", "message"),
    [
        (None, "requires the crown anchor"),
        ((-1, 200), "lies outside the source image"),
        ((32, 324), "would clip the artwork"),
    ],
)
def test_registration_rejects_bad_anchors(anchor, message):
    with pytest.raises(ValueError, match=message):
        export_png(companion_jobs()[6], _candidate(), anchor)


def test_master_and_portrait_exports():
    original = _candidate()
    master, *_, portrait = companion_jobs()
    assert export_png(master, original, None) == original
    with Image.open(BytesIO(export_png(portrait, original, None))) as result:
        assert result.size == (512, 512)
        assert result.mode == "RGBA"
    with pytest.raises(ValueError, match="does not use a registration anchor"):
        export_png(portrait, original, (432, 324))


def test_common_scale_keeps_companion_crown_at_the_registration_point():
    job = companion_jobs()[6]
    with Image.open(BytesIO(export_png(job, _candidate(), (432, 324), 0.75))) as result:
        assert result.size == (512, 512)
        assert result.getpixel(ACCESSORY_PIVOT) == (0, 0, 255, 255)
    with pytest.raises(ValueError, match="registration scale"):
        export_png(job, _candidate(), (432, 324), 1.1)
