from pathlib import Path

import pytest
from PIL import Image

from nani_pix_bot.commands.newyear_archive_views import (
    Page,
    album_view,
    parse_page,
    replay_view,
)
from nani_pix_bot.services.seasons.marathon import Progress


@pytest.mark.parametrize("owned", [0, 1, 35, 36])
@pytest.mark.parametrize("lang", ["en", "ru"])
def test_gallery_overall_meter_and_six_sets(owned, lang):
    page = Page("album", 52, 4)
    view = album_view(page, frozenset(range(1, owned + 1)), 4, lang)
    assert view is not None
    assert f"{owned}/36" in view.text
    assert len(view.rows) == 8
    for row in view.rows:
        for button in row:
            assert isinstance(button.callback_data, str)
            assert len(button.callback_data.encode()) <= 64


def test_tampered_card_button_cannot_read_hidden_media(tmp_path):
    path = tmp_path / "album"
    path.mkdir()
    Image.new("RGB", (16, 9), "red").save(path / "01.webp")
    page = Page("card", 52, 4, 1)
    assert album_view(page, frozenset(), 4, "en", assets=tmp_path) is None
    view = album_view(page, frozenset({1}), 4, "en", assets=tmp_path)
    assert view is not None
    assert view.photo


def test_visitor_can_browse_without_room_display_and_missing_media_has_caption(tmp_path):
    page = Page("card", 52, 4, 1)
    view = album_view(page, frozenset({1}), 7, "en", assets=tmp_path)
    assert view is not None
    assert view.photo is None
    assert "Arrival" in view.text
    assert "illustration is unavailable" in view.text
    assert not any(
        str(button.callback_data).startswith("ny:d:") for row in view.rows for button in row
    )


@pytest.mark.parametrize(
    "raw", ["ny:c:52:4:37", "ny:s:52:4:0", "ny:e:52:4:10", "ny:c:52:4:-1", "ny:c:0:4:1"]
)
def test_stale_buttons_are_rejected(raw):
    assert parse_page(raw) is None


def test_replay_reads_archived_unlocks_without_granting(tmp_path):
    page = Page("episode", 52, 4, 6)
    progress = Progress(9, frozenset({1, 6}))
    view = replay_view(page, progress, "ru", assets=Path(tmp_path))
    assert view is not None
    assert "Ещё одну серию" in view.text
    assert view.photo is None
    assert progress.chapters == frozenset({1, 6})
    assert replay_view(Page("episode", 52, 4, 7), progress, "ru") is None
