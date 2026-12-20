from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from nani_pix_bot.jobs import announcements
from nani_pix_bot.models.enums import OutboxKind, SeasonStatus
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.newyear_glitches import RUN_ID
from nani_pix_bot.services.achievements import outbox
from nani_pix_bot.services.cards import SeasonBanner, backgrounds
from nani_pix_bot.services.cards.render import CARD_SIZE
from nani_pix_bot.services.seasons import lifecycle, schedule


@pytest.mark.parametrize(
    ("lang", "headlines"),
    [
        ("EN", ("Coming soon", "Season started", "Season over")),
        ("RU", ("Скоро", "Сезон начался", "Сезон завершён")),
    ],
)
def test_newyear_lifecycle_renders_localized_announcements(
    session, monkeypatch, set_group_tz, tmp_path, lang, headlines
) -> None:
    runs = dict(registry.all_runs())
    runs[RUN_ID] = replace(runs[RUN_ID], draft=False)
    monkeypatch.setattr(registry, "all_runs", lambda: runs)
    set_group_tz("Europe/Moscow")
    tz = ZoneInfo("Europe/Moscow")
    start = datetime(2026, 12, 26, tzinfo=tz).astimezone(UTC)
    end = datetime(2027, 1, 11, tzinfo=tz).astimezone(UTC)
    request = schedule.ScheduleRequest(RUN_ID, start, end, admin_id=7)
    season = schedule.schedule(session, request, start - timedelta(days=1))
    phases = (
        (OutboxKind.SEASON_TEASER, SeasonStatus.SCHEDULED, None, "teaser.jpg"),
        (OutboxKind.SEASON_START, SeasonStatus.ACTIVE, start, "key_visual.jpg"),
        (OutboxKind.SEASON_END, SeasonStatus.ENDED, end, "finale.jpg"),
    )
    art = backgrounds.SEASON_ART_DIR / RUN_ID

    for (kind, status, boundary, filename), headline in zip(phases, headlines, strict=True):
        if boundary is not None:
            lifecycle.advance(session, boundary)
        assert season.status == status
        (row,) = [row for row in outbox.pending(session, 20) if row.kind == kind]
        assert row.payload["season_id"] == season.id
        post = announcements._render(session, row, lang)
        assert post is not None
        assert isinstance(post.card, SeasonBanner)
        assert post.card.headline == headline
        assert post.card.title == runs[RUN_ID].name(lang)
        assert post.card.subtitle == "26.12 00:00 \u2013 11.01 00:00 (Europe/Moscow)"
        assert post.background == (art / filename).read_bytes()

        png = announcements._draw(post, [])
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            assert image.size == CARD_SIZE
            image.verify()
        phase = kind.value.removeprefix("season_")
        (tmp_path / f"newyear-{phase}-{lang.lower()}.png").write_bytes(png)


@pytest.mark.parametrize("run_id", [RUN_ID, "sakura_1", "yokai_1"])
def test_key_visual_when_no_announcement_art_applies(monkeypatch, tmp_path, run_id) -> None:
    monkeypatch.setattr(backgrounds, "SEASON_ART_DIR", tmp_path)
    folder = tmp_path / run_id
    folder.mkdir()
    (folder / "key_visual.webp").write_bytes(b"key visual")
    if run_id != RUN_ID:
        (folder / "teaser.jpg").write_bytes(b"legacy teaser")
        (folder / "finale.jpg").write_bytes(b"legacy finale")

    for kind in (OutboxKind.SEASON_TEASER, OutboxKind.SEASON_START, OutboxKind.SEASON_END):
        assert backgrounds.season_background(run_id, announcement=kind) == b"key visual"
    assert backgrounds.season_background(run_id) == b"key visual"
