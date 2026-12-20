from io import BytesIO
from typing import cast

import pytest
from PIL import Image, ImageChops, ImageDraw

from nani_pix_bot.models.enums import CosmeticSlot, PixelAlgorithm, RevealEffect
from nani_pix_bot.seasons import newyear_visuals
from nani_pix_bot.services.cosmetics import reveal_choice
from nani_pix_bot.services.mascot import Pose
from nani_pix_bot.services.reveal import encode, overlays, pipeline, store
from nani_pix_bot.services.reveal.effects import newyear_transitions
from tests.services.reveal.ffprobe_helpers import decode_clean, decode_frames, probe_stream

_TRANSITIONS = [
    item.look for item in newyear_visuals.ITEMS if item.slot is CosmeticSlot.HOST_TRANSITION
]
_WIN_EFFECTS = [item.look for item in newyear_visuals.ITEMS if item.slot is CosmeticSlot.WIN_EFFECT]
_SEASONAL_OVERLAYS = [key for key in _WIN_EFFECTS if key != overlays.DEFAULT_OVERLAY]


@pytest.fixture(scope="module")
def screenshot() -> bytes:
    image = Image.new("RGB", (192, 256), "navy")
    ImageDraw.Draw(image).ellipse((15, 20, 129, 210), fill="gold")
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize(
    ("key", "overlay"),
    tuple(zip(_TRANSITIONS, _SEASONAL_OVERLAYS, strict=True)),
)
def test_equipped_transition_and_win_effect_render(session, monkeypatch, screenshot, key, overlay):
    monkeypatch.setattr(reveal_choice.inventory, "look", lambda *_args: key)
    effect = reveal_choice.effect_for(session, 42)
    assert effect is RevealEffect[key]
    assert effect not in store.RANDOM_EFFECTS
    store.reserve(session, 1, effect, None)
    session.expire_all()
    slot = store.load(session)
    assert slot is not None
    assert slot.effect is effect

    algorithm = PixelAlgorithm.MEDIAN
    widths = (8, 24, 48, 96, 160)
    clear, stages = pipeline.prep(screenshot, algorithm, widths)
    frames = list(newyear_transitions.frames(clear, stages, effect))
    assert frames[0] == stages[0].tobytes()
    assert frames[-1] == clear.tobytes()
    assert len(set(frames)) >= 15
    pregen = pipeline.pregenerate(screenshot, algorithm, widths, effect, pipeline.Looks((overlay,)))
    ending = pipeline.Ending(pipeline.Badge(None, "@winner", overlay), pipeline.Nani(Pose.WIN))
    video = pipeline.finish(pregen, screenshot, ending)
    assert decode_clean(video)
    decoded = decode_frames(video, clear.size)
    last = decoded[-1]
    assert cast(tuple[int, int, int], last.getpixel((60, 105)))[0] > 230
    assert cast(tuple[int, int, int], last.getpixel((5, 105)))[2] > 95
    # Above the badge and mascot, any large color change is from the win particles.
    area = (0, 0, clear.width, 120)
    delta = ImageChops.difference(decoded[-40].crop(area), last.crop(area))
    assert delta.point(lambda value: 255 if value > 32 else 0).getbbox() is not None


@pytest.mark.parametrize("key", _WIN_EFFECTS)
def test_win_overlay_uses_the_existing_video_contract(key):
    clip, size = overlays.WIN_OVERLAYS[key](24)
    codec, width, height, count = probe_stream(clip)
    assert (codec, width, height) == ("qtrle", *size)
    assert 20 <= count <= encode.ENDING_FRAMES
    assert decode_clean(clip)
