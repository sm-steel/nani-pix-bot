"""Audit New Year prop requests and exercise the offline export pipeline."""

from io import BytesIO
from pathlib import Path
from shutil import copyfile

import pytest
from PIL import Image, ImageChops, ImageDraw

from scripts.ny27_art import (
    companions,
    manifest,
    props,
    props_alpha,
    props_export,
    props_generate,
    props_sheets,
    review,
)

_EMBLEMS = [
    "sneakers",
    "calendar",
    "chips",
    "seat",
    "clock",
    "thermos",
    "reel",
    "sunrise",
    "eyes",
    "antenna",
    "prism",
    "wrench",
    "tape",
    "dial",
    "alarm",
    "remote",
    "portfolio",
    "binder",
    "print",
    "noodles",
    "mask",
    "lock",
    "owl",
    "frames",
    "microphone",
    "clipboard",
    "thread",
    "spotlight",
    "dominoes",
    "lens",
    "arrow",
    "sofa",
    "paw",
    "heart",
    "leash",
    "bow",
    "moon",
    "double_paw",
    "snowflake",
    "pixels",
    "brush",
    "plinth",
    "door",
    "signature",
    "museum",
    "chandelier",
    "projector",
    "keys",
    "circle",
    "ribbon",
    "wand",
    "star",
    "headphones",
    "pliers",
    "bouquet",
    "birds",
    "box",
    "hand",
    "confetti",
    "coin",
    "sled",
    "spark",
    "envelope",
    "mitten",
    "slip",
    "hanger",
    "page",
    "bag",
    "bells",
    "list",
    "mandarin",
    "fuji",
]
_GIFTS = [
    "music_box",
    "snow_lantern",
    "toy_train",
    "paper_crane",
    "scarf",
    "bell",
    "earmuffs",
    "star",
    "nani_postcard",
    "hina_postcard",
    "rei_postcard",
    "souta_postcard",
    "ribbon",
    "candy",
    "surprise",
    "gratitude",
]
_TROPHIES = [
    "golden_remote",
    "crystal_snow_globe",
    "platinum_mandarin",
    "last_cup_noodles",
    "broken_projector",
    "golden_kotatsu",
    "animation_archive",
    "companion_keeper",
    "marathon_medal",
    "midnight_champion",
    "true_ending_crystal",
    "new_year_memorial",
    "engraved_remote",
    "engraved_coin",
    "engraved_clapperboard",
    "bond_mochi",
    "bond_mikan",
    "bond_yuki",
    "bond_glitch",
    "bond_kotatsu",
    "bond_hoshi",
]
_PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")
_PERSONAL = (
    ("beret", "bow"),
    ("leaf_crown", "blossom"),
    ("mittens", "crystal"),
    ("visor", "antenna"),
    ("cape", "blanket"),
    ("halo", "comet"),
)
_JOBS = {job.key: job for job in props.props_jobs()}


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _candidate(bounds: tuple[int, int, int, int] = (256, 200, 768, 720)) -> bytes:
    image = Image.new("RGBA", (1024, 1024))
    ImageDraw.Draw(image).ellipse(bounds, fill="#ec8087")
    return _png(image)


def _sheet(count: int = 8) -> Image.Image:
    image = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(image)
    for index in range(count):
        x, y = index % 4 * 256, index // 4 * 256
        draw.rectangle((x + 48, y + 72, x + 120 + index, y + 155), fill="#a3e6ee")
    return image


def test_catalogue_covers_stable_runtime_keys():
    tiers = {f"achievements/borders/{tier}" for tier in ("bronze", "silver", "gold")}
    accessories = {f"companions/accessories/{key}" for keys in _PERSONAL for key in keys}
    assert set(_JOBS) == (
        {f"achievements/{key}" for key in _EMBLEMS}
        | tiers
        | accessories
        | {f"trophies/{key}" for key in _TROPHIES}
        | {f"gifts/{key}" for key in (*_GIFTS, "wrapped", "opened", "ornament")}
    )
    assert len(_JOBS) == len(props.props_jobs()) == 127
    assert len({job.prompt for job in _JOBS.values()}) == len(_JOBS)
    assert all(job.output == props.RUNTIME / f"{job.key}.png" for job in _JOBS.values())


def test_canonical_references_and_accessory_eligibility():
    assert _JOBS["gifts/nani_postcard"].references == manifest.NANI
    for person in ("hina", "rei", "souta"):
        assert _JOBS[f"gifts/{person}_postcard"].references == (
            manifest.CLUB / person / "master.png",
        )
    targets = props.accessory_targets()
    assert len(targets) == 16
    for pet in _PETS:
        assert _JOBS[f"trophies/bond_{pet}"].references == (
            Path(f"assets/mascot/companions/{pet}/master.png"),
        )
    for key in ("scarf", "bell", "earmuffs", "star"):
        assert targets[f"gifts/{key}"] == _PETS
    for pet, keys in zip(_PETS, _PERSONAL, strict=True):
        for key in keys:
            assert targets[f"companions/accessories/{key}"] == (pet,)
    for key, pets in targets.items():
        job = _JOBS[key]
        assert job.references == tuple(
            Path(f"assets/mascot/companions/{p}/master.png") for p in pets
        )
        assert job.runtime_size == 512
        assert job.accessory_pivot == companions.ACCESSORY_PIVOT


def test_request_manifest_batches_only_reference_free_jobs():
    requests = props_export.request_manifest()
    assert {row["model"] for row in requests} == {"gpt-image-2.6-sunburst"}
    cells = [key for row in requests for key in row.get("cells", [])]
    assert set(cells) == {key for key, job in _JOBS.items() if not job.references}
    assert len(cells) == len(set(cells))
    assert all(row["background"] == "transparent" for row in requests)


def test_crop_stages_every_cell_for_export(tmp_path):
    data = _png(_sheet())
    props_sheets.persist_crops(tmp_path, "emblems-5", data)
    props_sheets.persist_crops(tmp_path, "emblems-5", data)
    jobs = props.object_batches()["emblems-5"]
    props_export.export_approved(tmp_path, jobs)
    props_export.export_approved(tmp_path, jobs)
    for job in jobs:
        with Image.open(tmp_path / job.output) as result:
            assert result.size == (256, 256)
            assert result.mode == "RGBA"
            assert result.getpixel((0, 0)) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    ("count", "message"),
    [(7, "fuji sprite cell is empty"), (9, "artwork in unused cell 9")],
)
def test_sheet_requires_exact_cell_count(count, message):
    with pytest.raises(ValueError, match=message):
        props_sheets.split_sheet("emblems-5", _png(_sheet(count)))


def test_sheet_rejects_art_across_gutter():
    image = _sheet()
    ImageDraw.Draw(image).rectangle((248, 72, 270, 120), fill="#fa5306")
    with pytest.raises(ValueError, match="slip sprite cell overlaps its gutter"):
        props_sheets.split_sheet("emblems-5", _png(image))


def test_approval_validates_entire_batch_before_writing(tmp_path):
    jobs = props.object_batches()["emblems-5"]
    props_sheets.persist_crops(tmp_path, "emblems-5", _png(_sheet()))
    invalid = tmp_path / review.candidate_path(jobs[-1])
    invalid.write_bytes(_candidate((0, 0, 100, 100)))
    with pytest.raises(ValueError, match="touching the canvas edge"):
        props_export.export_approved(tmp_path, jobs)
    assert not (tmp_path / jobs[0].output).exists()


def test_generation_retains_rejected_source_for_inspection(tmp_path, monkeypatch):
    source = _png(Image.new("RGBA", (1024, 1024), "#fff5e4"))
    monkeypatch.setattr(props_generate, "generate", lambda job, root: source)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["props_generate", "achievements/sneakers"])
    assert props_generate.main() == 1
    rejected = tmp_path / ".ny27-art/rejected/achievements/sneakers.png"
    assert rejected.read_bytes() == source
    assert not (tmp_path / review.candidate_path(_JOBS["achievements/sneakers"])).exists()


def test_alpha_cleanup_removes_faint_noise_and_preserves_partial_coverage():
    source = Image.new("RGBA", (1024, 1024), (30, 25, 30, 1))
    ImageDraw.Draw(source).rectangle((256, 256, 768, 768), fill=(85, 105, 55, 128))
    with Image.open(BytesIO(props_alpha.clear_alpha_noise(_png(source)))) as result:
        assert result.getchannel("A").getpixel((0, 0)) == 0
        assert result.getpixel((512, 512)) == (85, 105, 55, 128)


def test_border_requires_a_transparent_center():
    job = _JOBS["achievements/borders/gold"]
    with pytest.raises(ValueError, match="tier border center is not transparent"):
        props_export.export_prop(job, _candidate())
    image = Image.new("RGBA", (1024, 1024))
    ImageDraw.Draw(image).ellipse((128, 128, 896, 896), outline="#f2bc48", width=34)
    with Image.open(BytesIO(props_export.export_prop(job, _png(image)))) as result:
        assert result.getchannel("A").getpixel((128, 128)) == 0


def test_accessory_registers_and_previews_all_eligible_poses(tmp_path):
    candidate = _candidate((508, 366, 586, 444))
    job = _JOBS["gifts/scarf"]
    anchor = (540, 398)
    path = tmp_path / review.candidate_path(job)
    path.parent.mkdir(parents=True)
    path.write_bytes(candidate)
    props_export.export_approved(tmp_path, (job,), anchor)
    overlay = props.RUNTIME / "companions/accessories/scarf.png"
    assert (tmp_path / overlay).read_bytes() == (tmp_path / job.output).read_bytes()
    for pet in _PETS:
        for pose in (
            "idle",
            "happy",
            "sleeping",
            "excited",
            "confused",
            "sad",
            "celebrating",
            "special",
            "bond",
        ):
            path = tmp_path / companions.RUNTIME / pet / f"{pose}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            sprite = Image.new("RGBA", (512, 512))
            ImageDraw.Draw(sprite).ellipse((205, 192, 307, 310), fill="#34baca")
            sprite.save(path)
    with Image.open(BytesIO(props_export.export_prop(job, candidate, anchor))) as exported:
        alpha = exported.getchannel("A")
        assert alpha.getpixel(companions.ACCESSORY_PIVOT) == 255
        assert alpha.getpixel((0, 0)) == 0
    sheet = props_export.accessory_contact(tmp_path, job, candidate, anchor)
    assert sheet.size == (1040, 646)
    assert sheet.getpixel((106, 49)) != sheet.getpixel((156, 49))
    accessory_pixel = sheet.getpixel((130, 66))
    assert isinstance(accessory_pixel, tuple)
    assert accessory_pixel[0] > 200
    assert accessory_pixel[2] < 180


def test_ornament_serial_is_rendered_locally(tmp_path):
    font = Path("src/nani_pix_bot/assets/fonts/NotoSans-Bold.ttf")
    (tmp_path / font).parent.mkdir(parents=True)
    copyfile(font, tmp_path / font)
    path = tmp_path / _JOBS["gifts/ornament"].output
    path.parent.mkdir(parents=True)
    base = Image.new("RGBA", (384, 384), "#e8dcd4")
    base.save(path)
    sample = props_export.numbered_ornament(tmp_path, 15)
    assert sample.tobytes() != props_export.numbered_ornament(tmp_path, 16).tobytes()
    bounds = ImageChops.difference(sample.convert("RGB"), base.convert("RGB")).getbbox()
    assert bounds is not None
    assert 201 <= bounds[1] < bounds[3] <= 245
    with pytest.raises(ValueError, match="serial must be positive"):
        props_export.numbered_ornament(tmp_path, 0)


def test_universal_overlay_is_exported_at_each_pets_calibration(tmp_path):
    job = _JOBS["gifts/scarf"]
    path = tmp_path / review.candidate_path(job)
    path.parent.mkdir(parents=True)
    path.write_bytes(_candidate())
    props_export.export_approved(tmp_path, (job,))
    bounds = {}
    for path, pet in props.accessory_variants(job).items():
        with Image.open(tmp_path / path) as result:
            assert result.size == (512, 512)
            bounds[pet] = result.getchannel("A").getbbox()
    assert set(bounds) == set(_PETS)
    assert len(set(bounds.values())) == 6
    assert (tmp_path / job.output).is_file()
