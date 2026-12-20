from datetime import UTC, datetime, timedelta

import pytest

from nani_pix_bot.commands.achievements import browser, newyear_gallery
from nani_pix_bot.commands.helpers.rich import md_escape
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.achievements import engine, names, newyear
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID, SLOTS
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR

_START = datetime(2026, 12, 26, tzinfo=UTC)


def test_gallery_emblems_match_the_shipped_artwork():
    folder = SEASON_ART_DIR / RUN_ID / "achievements"
    assert {slot.emblem for slot in SLOTS} == {path.stem for path in folder.glob("*.png")}


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_newyear_gallery_empty_partial_full_and_archive(session, lang):
    season = SeasonSchedule(
        run_id="newyear_1",
        start_at=_START,
        end_at=_START + timedelta(days=16),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add_all([season, Player(telegram_user_id=1)])
    session.flush()
    empty, keyboard = newyear_gallery.view(session, 1, 0, lang)
    callbacks = [str(button.callback_data) for row in keyboard.inline_keyboard for button in row]
    assert [browser.parse(code) for code in callbacks[:9]] == [("n", [i]) for i in range(9)]
    assert all(len(code.encode("utf-8")) < 64 for code in callbacks)
    assert "72" in empty
    assert "0/108" in empty
    assert empty.count("\n- ") == 8
    secrets = [slot for slot in SLOTS if slot.category == "marathon" and slot.definition.hidden]
    for slot in secrets:
        assert md_escape(names.name(slot.definition, 0, lang)) not in empty
        assert md_escape(names.description(slot.definition, 0, lang)) not in empty
        assert slot.emblem not in empty

    action = newyear.Action(season.id, "game", "first-completions")
    newyear.record_action(session, action, {1: {"marathon_runner": ["1", "2", "3", "4"]}})
    partial, _ = newyear_gallery.view(session, 1, 0, lang)
    assert "2/108" in partial
    assert "4/12" in partial
    assert "75 💠" in partial

    period = newyear.period_key(season.id)
    with engine.digest(session, None):
        for slot in SLOTS:
            held = engine.held_tiers(session, 1, slot.definition.key, period)
            for tier in range(1, len(slot.definition.tiers) + 1):
                if tier not in held:
                    engine.grant(session, engine.GrantRequest(1, slot.definition.key, tier, period))
    season.status = SeasonStatus.ENDED
    session.flush()
    archived, _ = newyear_gallery.view(session, 1, 0, lang)
    assert "108/108" in archived
    assert "450 🏆" in archived
    assert "1650 💠" in archived
    for slot in secrets:
        assert md_escape(names.name(slot.definition, 0, lang)) in archived
    ordinary, markup = browser.browse_view(session, browser.Browse(1, 1), lang)
    assert ordinary
    assert any(
        button.callback_data == "ach:n:0" for row in markup.inline_keyboard for button in row
    )


def test_locked_secret_never_reads_an_art_file(monkeypatch):
    secret = next(slot for slot in SLOTS if slot.definition.hidden)

    def forbidden(*_args, **_kwargs):
        pytest.fail("locked secret tried to open its image")

    monkeypatch.setattr(newyear_gallery.Image, "open", forbidden)
    tile = newyear_gallery._emblem(newyear_gallery._Entry(secret, [], 0))
    assert tile.size == (144, 144)
