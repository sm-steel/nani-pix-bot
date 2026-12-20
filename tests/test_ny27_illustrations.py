"""Verify illustration coverage, review gates and runtime exports without network access."""

import json
from collections import Counter
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from nani_pix_bot.services.cards.season_card import SeasonBanner, render_season_banner
from scripts.ny27_art import illustrations
from scripts.ny27_art.illustration_briefs import PETS
from scripts.ny27_art.illustration_export import export_approved, render_candidate, review_sheet
from scripts.ny27_art.illustration_manifest import RUN_ASSETS, Illustration, illustration_jobs
from scripts.ny27_art.manifest import CLUB, MASCOT, NANI
from scripts.ny27_art.review import candidate_path

JOBS = {spec.job.output.relative_to(RUN_ASSETS).as_posix(): spec for spec in illustration_jobs()}


def _png(image: Image.Image) -> bytes:
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def _candidate(root: Path, key: str, image: Image.Image) -> Illustration:
    spec = JOBS[key]
    path = root / candidate_path(spec.job)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png(image))
    return spec


def test_manifest_inventory():
    specs = illustration_jobs()
    assert len(specs) == len({spec.job.key for spec in specs}) == len(JOBS) == 72
    expected = {
        "key_visual.jpg",
        "teaser.jpg",
        "finale.jpg",
        "stamp.png",
        "stamp_plus.png",
        "grade/warm_edges.png",
        "grade/snow.png",
        *(
            f"glitches/{kind}.webp"
            for kind in (
                "microsleep",
                "broken_projector",
                "dream_sequence",
                "wrong_channel",
            )
        ),
        *(f"omikuji/{kind}.png" for kind in ("daikichi", "kichi", "shokichi", "kyo")),
        *(f"album/{number:02}.webp" for number in range(1, 37)),
        *(f"story/{number:02}.webp" for number in range(1, 10)),
        *(
            f"friends/{who}/{kind}.webp"
            for who in ("nani", "hina", "rei", "souta")
            for kind in ("vignette", "signed", "portrait")
        ),
    }
    assert set(JOBS) == expected
    assert tuple(
        Counter(spec.group for spec in specs if spec.group.startswith("album/")).values()
    ) == (
        6,
        6,
        6,
        6,
        6,
        6,
    )
    assert len({spec.job.prompt for spec in specs}) == len(specs)


def test_required_reference_sets():
    for spec in JOBS.values():
        references = spec.job.references
        assert len(set(references)) == len(references)
        assert set(NANI).intersection(references) in (set(), set(NANI))
        if "Nani Pix" in spec.job.prompt:
            assert set(NANI).issubset(references)
    assert JOBS["teaser.jpg"].job.references == ()
    assert JOBS["omikuji/kyo.png"].job.references == NANI
    assert JOBS["friends/rei/signed.webp"].job.references == (CLUB / "rei/master.png",)
    absence = JOBS["story/05.webp"].job
    assert absence.references == (
        *NANI,
        CLUB / "rei/master.png",
        CLUB / "hina/master.png",
        CLUB / "lineup.png",
    )
    assert "untouched noodles" in absence.prompt
    assert CLUB / "souta/master.png" in JOBS["story/06.webp"].job.references
    for chapter in ("08", "09"):
        references = JOBS[f"story/{chapter}.webp"].job.references
        assert all(MASCOT / "companions" / pet / "master.png" in references for pet in PETS)


def test_offline_manifest_and_unready_references(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(illustrations, "ROOT", tmp_path)
    assert illustrations.main(["manifest", "season"]) == 0
    requests = json.loads(capsys.readouterr().out)
    assert len(requests) == 15
    assert {job["model"] for job in requests} == {"gpt-image-2.6-sunburst"}
    assert requests[0]["background"] == "opaque"
    assert requests[-1]["background"] == "transparent"
    assert illustrations.main(["check-references", "story"]) == 1
    assert "assets/mascot/club/lineup.png" in capsys.readouterr().err
    assert illustrations.main(["check-references", "album/clubroom"]) == 1
    assert list(tmp_path.iterdir()) == []


def test_landscape_exports_use_center_crop(tmp_path: Path):
    image = Image.new("RGB", (1536, 1024), "#803c14")
    ImageDraw.Draw(image).rectangle((0, 0, 1535, 79), fill="#ffffff")
    for key, file_type in (("key_visual.jpg", "JPEG"), ("album/01.webp", "WEBP")):
        spec = _candidate(tmp_path, key, image)
        assert export_approved(spec, tmp_path) == (spec.job.output,)
        with Image.open(tmp_path / spec.job.output) as result:
            assert (result.size, result.mode, result.format) == ((1536, 864), "RGB", file_type)
            assert result.getpixel((700, 0)) == pytest.approx((128, 60, 20), abs=3)


@pytest.mark.parametrize(
    ("key", "headline", "title"),
    [
        ("teaser.jpg", "Coming soon", "One More Episode!"),
        ("key_visual.jpg", "Марафон открыт", "Ещё одну серию!"),
        ("finale.jpg", "До новых встреч", "Ещё одну серию!"),
    ],
)
def test_season_exports_render_with_localized_overlays(tmp_path: Path, key, headline, title):
    cover = _candidate(tmp_path, key, Image.new("RGB", (1536, 1024), "#303257"))
    stamp = Image.new("RGBA", (1024, 1024))
    ImageDraw.Draw(stamp).ellipse((80, 80, 900, 900), fill="#d39a45")
    seal = _candidate(tmp_path, "stamp.png", stamp)
    background = (tmp_path / export_approved(cover, tmp_path)[0]).read_bytes()
    seal_bytes = (tmp_path / export_approved(seal, tmp_path)[0]).read_bytes()
    banner = SeasonBanner(headline, title, "26.12\u201311.01", stamp=seal_bytes)

    rendered = render_season_banner(banner, background)

    assert rendered != render_season_banner(banner)
    with Image.open(BytesIO(rendered)) as image:
        assert image.size == (1200, 630)


def test_portrait_exports_framed_variant_and_retries(tmp_path: Path):
    image = Image.new("RGB", (1536, 1024), "#605060")
    ImageDraw.Draw(image).rectangle((0, 0, 1535, 79), fill="#ffffff")
    spec = _candidate(tmp_path, "friends/rei/portrait.webp", image)
    first, framed = export_approved(spec, tmp_path)
    assert framed == RUN_ASSETS / "friends/rei/framed.webp"
    assert export_approved(spec, tmp_path) == (first, framed)
    with Image.open(tmp_path / first) as result:
        assert result.getpixel((768, 28)) == (255, 255, 255)
    with Image.open(tmp_path / framed) as result:
        assert result.size == (1536, 864)
        assert result.getpixel((0, 0)) != result.getpixel((768, 432))
    candidate = Image.new("RGB", image.size, "#708070")
    replacement = _candidate(tmp_path, "friends/rei/portrait.webp", candidate)
    with pytest.raises(FileExistsError, match="different content"):
        export_approved(replacement, tmp_path)


def test_signature_is_composited_only_on_signed_illustration():
    source = _png(Image.new("RGB", (1536, 1024), "#302440"))
    unsigned = render_candidate(JOBS["friends/hina/vignette.webp"], source)
    signed = render_candidate(JOBS["friends/hina/signed.webp"], source)
    assert unsigned.tobytes() != signed.tobytes()
    assert unsigned.crop((0, 0, 1350, 864)).tobytes() == signed.crop((0, 0, 1350, 864)).tobytes()


def test_transparent_exports_and_stage_center(tmp_path: Path):
    stamp = Image.new("RGBA", (1024, 1024))
    ImageDraw.Draw(stamp).ellipse((80, 80, 900, 900), fill="#d39a45")
    spec = _candidate(tmp_path, "stamp.png", stamp)
    export_approved(spec, tmp_path)
    with Image.open(tmp_path / spec.job.output) as result:
        assert (result.mode, result.size, result.getpixel((0, 0))) == (
            "RGBA",
            (512, 512),
            (0, 0, 0, 0),
        )
    overlay = Image.new("RGBA", (1536, 1024))
    overlay.putpixel((8, 100), (255, 203, 160, 90))
    grade = render_candidate(JOBS["grade/snow.png"], _png(overlay))
    assert grade.getpixel((8, 20)) == pytest.approx((255, 203, 160, 90), abs=2)
    overlay.putpixel((768, 512), (255, 203, 160, 1))
    with pytest.raises(ValueError, match="stage center"):
        render_candidate(JOBS["grade/snow.png"], _png(overlay))


@pytest.mark.parametrize(
    ("key", "mode", "size", "match"),
    [
        ("stamp.png", "RGBA", (100, 100), "requires one"),
        ("stamp.png", "RGBA", (1024, 1024), "visible art"),
        ("stamp.png", "RGB", (1024, 1024), "transparent alpha"),
        ("story/01.webp", "RGBA", (1536, 1024), "opaque scene"),
    ],
)
def test_invalid_candidate_does_not_export(tmp_path: Path, key, mode, size, match):
    spec = _candidate(tmp_path, key, Image.new(mode, size))
    with pytest.raises(ValueError, match=match):
        export_approved(spec, tmp_path)
    assert not (tmp_path / spec.job.output).exists()


def test_album_review_sheet_requires_all_requested_art(tmp_path: Path):
    image = Image.new("RGB", (1536, 1024), "#596731")
    first = _candidate(tmp_path, "album/01.webp", image)
    second = JOBS["album/02.webp"]
    with pytest.raises(ValueError, match="missing candidates for illustrations/album/02"):
        review_sheet((first, second), tmp_path)
    _candidate(tmp_path, "album/02.webp", image)
    sheet = review_sheet((first, second), tmp_path)
    assert sheet.size == (760, 156)
    assert all(sheet.getpixel(point) == (89, 103, 49) for point in ((10, 30), (220, 30), (310, 38)))
    assert sheet.getpixel((310, 27)) == (37, 34, 62)
