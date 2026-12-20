from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image, ImageChops

from nani_pix_bot.models.enums import PixelAlgorithm
from nani_pix_bot.seasons.newyear_glitches import WINTER_STYLE, GlitchKey
from nani_pix_bot.services import mascot
from nani_pix_bot.services.cosmetics import stage
from nani_pix_bot.services.mascot import Pose
from nani_pix_bot.services.ny27_social import art as companions
from nani_pix_bot.services.seasons import glitch_art, sleepy_glitch, styles, winter_grade


def _screenshot() -> bytes:
    out = BytesIO()
    Image.new("RGB", (192, 108), (75, 120, 160)).save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("key", list(GlitchKey))
def test_reaction_uses_the_matching_asset_outside_the_puzzle(key, monkeypatch):
    screenshot = _screenshot()
    monkeypatch.setattr(mascot, "add_to_png", lambda png, *_: png)
    look = stage.SeasonLook(glitch=sleepy_glitch.Glitch(key, 17))
    with Image.open(BytesIO(screenshot)) as original:
        result = stage.decorate_stage(screenshot, look, Pose.CAST, None, None)
        with Image.open(BytesIO(result)) as decorated:
            assert decorated.width == original.width
            assert decorated.height > original.height
            assert decorated.crop((0, 0, *original.size)).convert("RGB").tobytes() == (
                original.tobytes()
            )
    reaction = glitch_art.reaction(key)
    assert reaction is not None
    with Image.open(glitch_art.ART_DIR / "glitches" / f"{key}.webp") as expected:
        assert reaction.tobytes() == expected.convert("RGBA").tobytes()


def test_reaction_shares_the_stage_footer_with_a_companion(monkeypatch):
    screenshot = _screenshot()
    monkeypatch.setattr(mascot, "add_to_png", lambda png, *_: png)
    pet = companions.CompanionArt("mochi", companions.Pose.IDLE)
    with Image.open(BytesIO(companions.puzzle_still(screenshot, pet))) as plain:
        look = stage.SeasonLook(glitch=sleepy_glitch.Glitch(GlitchKey.MICROSLEEP, 0))
        with Image.open(
            BytesIO(stage.decorate_stage(screenshot, look, Pose.CAST, None, pet))
        ) as illustrated:
            assert illustrated.size == plain.size
            diff = ImageChops.difference(plain.convert("RGB"), illustrated.convert("RGB")).getbbox()
            assert diff is not None
            assert diff[1] >= 108
            assert diff[2] <= plain.width // 2


def test_missing_reaction_and_clean_stages_keep_the_existing_image(monkeypatch):
    screenshot = _screenshot()
    monkeypatch.setattr(mascot, "add_to_png", lambda png, *_: png)
    reaction = Mock(return_value=None)
    monkeypatch.setattr(glitch_art, "reaction", reaction)
    for number in (1, 2, sleepy_glitch.CLEAN_STAGE):
        look = stage.SeasonLook(
            glitch=sleepy_glitch.Glitch(GlitchKey.DREAM_SEQUENCE, 0), glitch_stage=number
        )
        assert stage.decorate_stage(screenshot, look, Pose.CAST, None, None) == screenshot
    reaction.assert_called_once_with(GlitchKey.DREAM_SEQUENCE)


def test_real_grade_assets_preserve_the_center_and_replace_the_procedural_edges():
    image = Image.new("RGB", (192, 108), (75, 120, 160))
    procedural = winter_grade.draw(image)
    authored = winter_grade.draw_with_art(image)
    assert authored.size == image.size
    center = (64, 32, 128, 76)
    assert authored.crop(center).tobytes() == procedural.crop(center).tobytes()
    assert authored.tobytes() != procedural.tobytes()


def test_grade_composites_both_layers_without_covering_the_center(monkeypatch):
    size = (24, 16)
    lights = Image.new("RGBA", size)
    snow = Image.new("RGBA", size)
    lights.putpixel((1, 1), (255, 0, 0, 255))
    snow.putpixel((22, 1), (0, 255, 0, 255))
    snow.putpixel((12, 8), (0, 255, 0, 255))
    monkeypatch.setattr(glitch_art, "grade_layers", lambda: (lights, snow))
    image = Image.new("RGB", size, "black")
    rendered = winter_grade.draw_with_art(image)
    assert rendered.getpixel((1, 1)) != rendered.getpixel((1, 2))
    assert rendered.getpixel((22, 1)) != rendered.getpixel((22, 2))
    assert rendered.getpixel((12, 8)) == winter_grade.draw(image).getpixel((12, 8))


def test_unreadable_grade_asset_keeps_the_procedural_style(tmp_path, monkeypatch):
    monkeypatch.setattr(glitch_art, "ART_DIR", tmp_path)
    grade = tmp_path / "grade"
    grade.mkdir()
    (grade / "warm_edges.png").write_bytes(b"bad png")
    snow = Image.new("RGBA", (16, 16))
    snow.putpixel((1, 1), (255, 255, 255, 255))
    snow.save(grade / "snow.png")
    image = Image.new("RGB", (192, 108), (75, 120, 160))
    assert winter_grade.draw_with_art(image).tobytes() == winter_grade.draw(image).tobytes()


def test_artwork_is_applied_before_glitch_and_clears_with_it(monkeypatch):
    screenshot = _screenshot()
    calls = []

    def authored(png):
        calls.append("art")
        return styles.apply_style(png, WINTER_STYLE)

    def glitch(png, _pick, _stage):
        calls.append("glitch")
        return png

    monkeypatch.setattr(winter_grade, "apply_art", authored)
    monkeypatch.setattr(sleepy_glitch, "apply", glitch)
    pick = sleepy_glitch.Glitch(GlitchKey.DREAM_SEQUENCE, 0)
    active = stage.SeasonLook(WINTER_STYLE, glitch=pick, glitch_stage=4)
    baseline = stage.SeasonLook(WINTER_STYLE)
    stage.stage_png_with(screenshot, 12, PixelAlgorithm.BOX, None, active)
    assert calls == ["art", "glitch"]
    calls.clear()
    clean = active._replace(glitch_stage=sleepy_glitch.CLEAN_STAGE)
    result = stage.stage_png_with(screenshot, 12, PixelAlgorithm.BOX, None, clean)
    assert result == stage.stage_png_with(screenshot, 12, PixelAlgorithm.BOX, None, baseline)
    assert "art" not in calls
