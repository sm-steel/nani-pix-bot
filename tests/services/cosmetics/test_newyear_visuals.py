from dataclasses import replace
from io import BytesIO

import pytest
from PIL import Image, ImageChops

from nani_pix_bot.models.enums import CosmeticSlot, PreviewKind
from nani_pix_bot.seasons import newyear_visuals, registry
from nani_pix_bot.services.cosmetics import frames, looks, newyear_frames, previews, profile
from tests.seasons.fake_runs.demo_1 import RUN

VIEWER = previews.Viewer(42, "@viewer", "Viewer")
_BANNERS = [item for item in newyear_visuals.ITEMS if item.slot is CosmeticSlot.PROFILE_BANNER]


def _resolved(item):
    return registry.ResolvedItem(f"newyear_1/{item.key}", replace(RUN, run_id="newyear_1"), item)


@pytest.mark.parametrize("item", newyear_visuals.ITEMS, ids=lambda item: item.key)
def test_visual_item_uses_its_normal_preview(item) -> None:
    resolved = _resolved(item)

    assert looks.problems(resolved) == []
    assert item.names["EN"]
    assert item.names["RU"]
    result = previews.render(resolved, "RU", VIEWER)
    if item.slot in {CosmeticSlot.PROFILE_BANNER, CosmeticSlot.HOST_FRAME}:
        assert result.kind is PreviewKind.PHOTO
        assert result.image
    else:
        assert result.kind is PreviewKind.VIDEO
        assert result.video is not None
        assert result.video[4:8] == b"ftyp"


@pytest.mark.parametrize("key", newyear_visuals.FRAME_KEYS)
def test_packaged_frame_keeps_a_narrow_puzzle_legible(key):
    source = Image.new("RGB", (48, 260), (48, 75, 110))
    out = BytesIO()
    source.save(out, "PNG")
    framed = Image.open(BytesIO(frames.apply_frame(out.getvalue(), key))).convert("RGB")
    assert framed.size == source.size
    change = ImageChops.difference(source, framed)
    assert change.getbbox() is not None
    assert change.crop((6, 32, 42, 228)).getbbox() is None


@pytest.mark.parametrize("size", [(320, 180), (40, 260), (260, 40)])
def test_live_frame_preserves_center_and_falls_back_when_art_is_missing(
    size, monkeypatch, tmp_path
):
    monkeypatch.setattr(newyear_frames, "ART_DIR", tmp_path)
    out = BytesIO()
    Image.new("RGB", size, "blue").save(out, "PNG")
    image = out.getvalue()
    for key in newyear_visuals.FRAME_KEYS:
        assert frames.apply_frame(image, key) == image
        path = tmp_path / f"{key}.png"
        Image.new("RGBA", (160, 90), "red").save(path)
        framed = Image.open(BytesIO(frames.apply_frame(image, key)))
        assert framed.size == size
        assert framed.getpixel((0, 0)) == (255, 0, 0)
        assert framed.getpixel((size[0] // 2, size[1] // 2)) == (0, 0, 255)


def test_missing_frame_does_not_produce_a_cacheable_preview(monkeypatch, tmp_path):
    monkeypatch.setattr(newyear_frames, "ART_DIR", tmp_path)
    item = next(item for item in newyear_visuals.ITEMS if item.slot is CosmeticSlot.HOST_FRAME)
    with pytest.raises(FileNotFoundError):
        previews.render(_resolved(item), "EN", VIEWER)


@pytest.mark.parametrize("item", _BANNERS, ids=lambda item: item.key)
def test_equipped_banner_loads_on_profile_and_falls_back(session, monkeypatch, tmp_path, item):
    resolved = _resolved(item)
    monkeypatch.setattr(profile.inventory, "equipped", lambda *_args: resolved)
    monkeypatch.setattr(profile, "season_background", lambda _run: b"season")
    path = looks.banner_path(resolved.run.run_id, item.look)
    assert profile._banner(session, VIEWER.player_id, ["sakura_1"]) == path.read_bytes()
    monkeypatch.setattr(looks, "SEASON_ART_DIR", tmp_path)
    assert profile._banner(session, VIEWER.player_id, ["sakura_1"]) == b"season"
