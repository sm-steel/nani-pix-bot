from dataclasses import replace
from io import BytesIO

import pytest
from PIL import Image

from nani_pix_bot.models.enums import CosmeticSlot, PreviewKind
from nani_pix_bot.seasons import newyear_visuals, registry
from nani_pix_bot.services.cosmetics import frames, looks, newyear_frames, previews, profile
from tests.seasons.fake_runs.demo_1 import RUN

VIEWER = previews.Viewer(42, "@viewer", "Viewer")
_BANNERS = [item for item in newyear_visuals.ITEMS if item.slot is CosmeticSlot.PROFILE_BANNER]


def _resolved(item):
    return registry.ResolvedItem(f"newyear_1/{item.key}", replace(RUN, run_id="newyear_1"), item)


@pytest.mark.parametrize("item", newyear_visuals.ITEMS, ids=lambda item: item.key)
def test_visual_item_uses_its_normal_preview(item, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(looks, "SEASON_ART_DIR", tmp_path)
    monkeypatch.setattr(newyear_frames, "ART_DIR", tmp_path)
    resolved = _resolved(item)
    if item.slot is CosmeticSlot.PROFILE_BANNER:
        path = looks.banner_path(resolved.run.run_id, item.look)
        path.parent.mkdir(parents=True)
        Image.new("RGB", (160, 90), "blue").save(path)
    elif item.slot is CosmeticSlot.HOST_FRAME:
        Image.new("RGBA", (160, 90), "red").save(tmp_path / f"{item.look}.png")
    monkeypatch.setattr(previews.pipeline, "preview_clip", lambda *_args: b"video")

    assert looks.problems(resolved) == []
    assert item.names["EN"]
    assert item.names["RU"]
    result = previews.render(resolved, "RU", VIEWER)
    if item.slot in {CosmeticSlot.PROFILE_BANNER, CosmeticSlot.HOST_FRAME}:
        assert result.kind is PreviewKind.PHOTO
        assert result.image
    else:
        assert result.kind is PreviewKind.VIDEO
        assert result.video == b"video"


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
    monkeypatch.setattr(looks, "SEASON_ART_DIR", tmp_path)
    monkeypatch.setattr(profile, "season_background", lambda _run: b"season")
    assert profile._banner(session, VIEWER.player_id, ["sakura_1"]) == b"season"
    path = looks.banner_path(resolved.run.run_id, item.look)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"equipped banner")
    assert profile._banner(session, VIEWER.player_id, ["sakura_1"]) == b"equipped banner"
