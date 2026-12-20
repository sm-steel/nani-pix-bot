from io import BytesIO
from itertools import product
from unittest.mock import Mock

import pytest
from PIL import Image, ImageChops

from nani_pix_bot.seasons.newyear_glitches import GlitchKey
from nani_pix_bot.services.seasons import sleepy_glitch, winter_grade


@pytest.mark.parametrize(
    ("index", "key"),
    list(enumerate(GlitchKey)),
)
def test_selects_each_glitch_at_29(index, key) -> None:
    rng = Mock()
    rng.randrange.side_effect = [29, index]
    rng.getrandbits.return_value = 123
    assert sleepy_glitch.roll(rng, forced=False) == sleepy_glitch.Glitch(key, 123)
    assert [call.args for call in rng.randrange.call_args_list] == [(100,), (4,)]
    rng.getrandbits.assert_called_once_with(63)


def test_at_30_only_the_event_day_gets_a_glitch() -> None:
    rng = Mock()
    rng.randrange.return_value = 30
    assert sleepy_glitch.roll(rng, forced=False) is None
    rng.getrandbits.assert_not_called()
    rng.reset_mock()
    rng.randrange.side_effect = [99, 2]
    rng.getrandbits.return_value = 0
    assert sleepy_glitch.roll(rng, forced=True) == sleepy_glitch.Glitch(GlitchKey.DREAM_SEQUENCE, 0)


def _grid(size: tuple[int, int]) -> Image.Image:
    image = Image.new("RGB", size)
    for x, y in product(range(image.width), range(image.height)):
        image.putpixel((x, y), (x * 11 % 256, y * 17 % 256, (x + y) * 13 % 256))
    return image


@pytest.mark.parametrize("key", list(GlitchKey))
@pytest.mark.parametrize("size", [(93, 51), (51, 93), (1, 2)])
def test_renders_same_seed_with_same_geometry(key, size) -> None:
    image = _grid(size)
    png = BytesIO()
    image.save(png, format="PNG")
    pick = sleepy_glitch.Glitch(key, 15)
    first = sleepy_glitch.apply(png.getvalue(), pick, 1)
    assert sleepy_glitch.apply(png.getvalue(), sleepy_glitch.Glitch(key, 15), 1) == first
    with Image.open(BytesIO(first)) as rendered:
        assert rendered.size == size
        if min(size) > 2:
            assert ImageChops.difference(rendered, image).getbbox()
    assert sleepy_glitch.apply(png.getvalue(), pick, 5) == png.getvalue()


@pytest.mark.parametrize("key", [GlitchKey.BROKEN_PROJECTOR, GlitchKey.WRONG_CHANNEL])
def test_seed_changes_spatial_layout(key) -> None:
    image = _grid((93, 51))
    first = sleepy_glitch.draw(image, sleepy_glitch.Glitch(key, 15), 1)
    second = sleepy_glitch.draw(image, sleepy_glitch.Glitch(key, 16), 1)
    assert ImageChops.difference(first, second).getbbox()


def test_microsleep_edges_recede_by_stage() -> None:
    image = Image.new("RGB", (40, 100), "white")
    pick = sleepy_glitch.Glitch(GlitchKey.MICROSLEEP, 0)
    for stage, inset in enumerate((20, 15, 10, 5), start=1):
        rendered = sleepy_glitch.draw(image, pick, stage)
        assert rendered.getpixel((20, inset - 1)) != (255, 255, 255)
        assert rendered.getpixel((20, inset)) == (255, 255, 255)
        assert rendered.getpixel((20, 100 - inset)) != (255, 255, 255)


def test_draw_failure_keeps_the_graded_stage(monkeypatch) -> None:
    png = BytesIO()
    _grid((24, 24)).save(png, format="PNG")
    monkeypatch.setattr(sleepy_glitch, "draw", Mock(side_effect=RuntimeError))
    pick = sleepy_glitch.Glitch(GlitchKey.DREAM_SEQUENCE, 0)
    assert sleepy_glitch.apply(png.getvalue(), pick, 1) == png.getvalue()


def test_winter_grade_warms_the_center_and_puts_snow_at_the_edges() -> None:
    image = Image.new("RGB", (240, 120), (85, 85, 85))
    graded = winter_grade.draw(image)
    center = graded.getpixel((120, 60))
    assert isinstance(center, tuple)
    red, green, blue = center
    assert red > green > blue
    assert graded.crop((60, 30, 180, 90)).getcolors() == [(7200, (red, green, blue))]
    _, brightest = graded.crop((0, 0, 36, 120)).getchannel("R").getextrema()
    assert isinstance(brightest, int)
    assert brightest > red + 30
    assert ImageChops.difference(graded, winter_grade.draw(image)).getbbox() is None
