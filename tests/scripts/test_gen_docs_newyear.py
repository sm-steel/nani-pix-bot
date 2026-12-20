"""New Year guide outputs use the production renderers and catalogue."""

from dataclasses import replace
from io import BytesIO
from itertools import combinations

import pytest
from PIL import Image

from nani_pix_bot.services import i18n, mascot
from scripts import gen_docs_cards

NEWYEAR = gen_docs_cards.NEWYEAR


@pytest.fixture
def illustrated_run(tmp_path, monkeypatch):
    art = tmp_path / "illustrations"
    (art / "glitches").mkdir(parents=True)
    Image.new("RGB", (480, 252), "navy").save(art / "key_visual.jpg")
    for filename in ("stamp.png", "stamp_plus.png"):
        Image.new("RGBA", (30, 30), "gold").save(art / filename)
    for i, key in enumerate(gen_docs_cards.GLITCHES):
        Image.new("RGB", (64, 32), (50 * i, 70, 150)).save(art / "glitches" / f"{key}.webp")
    monkeypatch.setattr(mascot, "COSTUME_DIR", tmp_path / "costumes")
    for i, key in enumerate(gen_docs_cards.costume_looks(NEWYEAR).values()):
        pose = mascot.pose_path(mascot.Pose.NOPE, key)
        pose.parent.mkdir(parents=True)
        Image.new("RGBA", (384, 480), (20 * i, 120, 110, 255)).save(pose)
    yield replace(NEWYEAR, illustrations=art)
    mascot.sized.cache_clear()
    mascot._source.cache_clear()


def test_newyear_writes_both_languages_and_the_shared_media(illustrated_run, tmp_path):
    out = tmp_path / "generated"
    gen_docs_cards.generate(out, (illustrated_run,))
    expected_banners = {
        "winter-clubroom",
        "rooftop",
        "clubroom",
        "snowy-station",
        "midnight-city",
        "snack-table",
        "winter-shrine",
    }
    for lang in gen_docs_cards.LANGS:
        assert (out / f"season-newyear-{lang}.webp").is_file()
        assert (out / f"season-newyear-plain-{lang}.webp").is_file()
        assert (out / f"profile-newyear-stamps-{lang}.webp").is_file()
        for banner in expected_banners:
            assert (out / f"profile-{banner}-{lang}.webp").is_file()
    glitches = {
        "glitch-microsleep.webp": "microsleep",
        "glitch-broken-projector.webp": "broken_projector",
        "glitch-dream-sequence.webp": "dream_sequence",
        "glitch-wrong-channel.webp": "wrong_channel",
    }
    assert {p.name for p in out.glob("glitch-*.webp")} == set(glitches)
    for name, key in glitches.items():
        source = illustrated_run.illustrations / "glitches" / f"{key}.webp"
        assert (out / name).read_bytes() == gen_docs_cards.webp(source.read_bytes())
    assert len(list(out.glob("frame-*.webp"))) == 6
    assert len(list(out.glob("costume-*.webp"))) == 10
    assert (out / "costume-winter-kotatsu.webp").is_file()
    assert (out / "costume-first-sunrise.webp").is_file()


@pytest.mark.parametrize("lang", gen_docs_cards.LANGS)
def test_newyear_season_and_win_badges_use_the_requested_language(illustrated_run, lang):
    season = gen_docs_cards.run(illustrated_run)
    preview = gen_docs_cards.season_banner(illustrated_run, lang)
    assert preview.title == season.name(lang.upper())
    assert preview.palette == season.palette
    assert preview.stamp == (illustrated_run.illustrations / "stamp.png").read_bytes()
    jobs = gen_docs_cards.clip_jobs(illustrated_run)
    badge = jobs[f"win-snowfall-{lang}.mp4"].badge
    assert badge is not None
    assert badge.handle == i18n.t("cosmetics.preview.you", lang)
    assert len(jobs) == 17


def test_newyear_costume_files_are_required_instead_of_falling_back(illustrated_run):
    pose = mascot.pose_path(mascot.Pose.NOPE, "first_sunrise")
    pose.unlink()
    with pytest.raises(FileNotFoundError, match="first_sunrise"):
        gen_docs_cards.costume_stills(illustrated_run)


def test_newyear_draft_waits_for_packaged_illustrations(monkeypatch, tmp_path):
    draft = replace(gen_docs_cards.run(NEWYEAR), draft=True)
    monkeypatch.setattr(gen_docs_cards, "DOCS_RUNS", (NEWYEAR,))
    monkeypatch.setattr(gen_docs_cards, "run", lambda _docs: draft)
    monkeypatch.setattr(gen_docs_cards, "SEASON_ART_DIR", tmp_path)
    assert NEWYEAR not in gen_docs_cards._available_runs()
    key_visual = tmp_path / NEWYEAR.run_id / "key_visual.jpg"
    key_visual.parent.mkdir()
    key_visual.touch()
    assert NEWYEAR in gen_docs_cards._available_runs()


def test_large_glitch_art_is_resized_without_stretching(illustrated_run):
    source = illustrated_run.illustrations / "glitches" / "dream_sequence.webp"
    Image.new("RGB", (1600, 900), "navy").save(source)
    with Image.open(
        BytesIO(gen_docs_cards.glitch_stills(illustrated_run)["glitch-dream-sequence.webp"])
    ) as image:
        assert image.size == (1120, 630)


def test_newyear_output_names_do_not_replace_earlier_seasons(illustrated_run):
    name_sets = []
    for docs in (*gen_docs_cards.DOCS_RUNS[:2], illustrated_run):
        names = set(gen_docs_cards.frame_stills(docs)) | set(gen_docs_cards.glitch_stills(docs))
        names |= {f"costume-{stem}.webp" for stem in gen_docs_cards.costume_looks(docs)}
        names |= set(gen_docs_cards.clip_jobs(docs))
        for lang in gen_docs_cards.LANGS:
            names |= set(gen_docs_cards.season_images(docs, lang))
        name_sets.append(names)
    assert all(not left & right for left, right in combinations(name_sets, 2))
