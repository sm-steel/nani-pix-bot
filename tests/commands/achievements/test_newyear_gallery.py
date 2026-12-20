from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from nani_pix_bot.commands.achievements import browser, newyear_gallery
from nani_pix_bot.commands.helpers.rich import md_escape
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.player import USERNAME_LENGTH, Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.achievements import engine, names, newyear
from nani_pix_bot.services.achievements.newyear_catalogue import CATEGORIES, RUN_ID, SLOTS
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR

_START = datetime(2026, 12, 26, tzinfo=UTC)


@pytest.fixture
def gallery_season():
    return SeasonSchedule(
        run_id=RUN_ID,
        start_at=_START,
        end_at=_START + timedelta(days=16),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )


def test_gallery_emblems_match_the_shipped_artwork():
    folder = SEASON_ART_DIR / RUN_ID / "achievements"
    assert {slot.emblem for slot in SLOTS} == {path.stem for path in folder.glob("*.png")}


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_newyear_gallery_empty_partial_full_and_archive(session, gallery_season, lang):
    season = gallery_season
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


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_each_category_localizes_and_escapes_player_names(session, gallery_season, lang, records):
    player_name = ("[Nani](https://bad.example) *" + "雪" * USERNAME_LENGTH)[:USERNAME_LENGTH]
    session.add_all([gallery_season, Player(telegram_user_id=1, first_name=player_name)])
    session.flush()
    for index, category in enumerate(CATEGORIES):
        body, markup = newyear_gallery.view(session, 1, index, lang)
        assert md_escape(player_name) in body
        assert player_name not in body
        assert md_escape(i18n.t(f"newyear_achievements.category.{category}", lang)) in body
        assert body.count("\n- ") == 8
        for row in markup.inline_keyboard:
            for button in row:
                data = button.callback_data
                assert isinstance(data, str)
                assert browser.parse(data) is not None
                assert len(data.encode("utf-8")) <= 64
        for slot in SLOTS:
            if slot.category == category and slot.definition.hidden:
                assert md_escape(names.name(slot.definition, 0, lang)) not in body
                assert md_escape(names.description(slot.definition, 0, lang)) not in body
    assert not any("missing i18n key" in message for _, message in records)


@pytest.mark.parametrize("lang", ["en", "ru"])
async def test_emblem_caption_localizes_earned_rarity_and_hides_secrets(
    session_factory, gallery_season, lang
):
    category = "marathon"
    secret = next(slot for slot in SLOTS if slot.category == category and slot.definition.hidden)
    visible = next(
        slot for slot in SLOTS if slot.category == category and not slot.definition.hidden
    )
    with session_factory.begin() as session:
        settings.set_language(session, lang)
        session.add_all([gallery_season, Player(telegram_user_id=1)])
        session.flush()
        with engine.digest(session, None):
            engine.grant(
                session,
                engine.GrantRequest(
                    1, visible.definition.key, 1, newyear.period_key(gallery_season.id)
                ),
            )
    context = Mock(bot_data={"session_factory": session_factory})
    context.bot.send_photo = AsyncMock()
    await newyear_gallery.show_emblems(
        Mock(from_user=Mock(id=1)), context, [CATEGORIES.index(category)]
    )
    call = context.bot.send_photo.await_args
    assert call is not None
    caption = call.kwargs["caption"]
    title = names.name(visible.definition, 1, lang)
    rarity = i18n.t("achievement.rarity.bronze", lang)
    assert f"{title} ({rarity})" in caption
    assert i18n.t("achievement.hidden", lang) in caption
    assert names.name(secret.definition, 0, lang) not in caption
    assert len(caption.encode("utf-16-le")) // 2 <= 1024


@pytest.mark.parametrize("lang", ["en", "ru"])
async def test_gallery_and_stale_emblem_tap_use_the_localized_unavailable_message(
    session_factory, lang
):
    with session_factory.begin() as session:
        settings.set_language(session, lang)
        body, keyboard = newyear_gallery.view(session, 1, 0, lang)
    expected = i18n.t("newyear_achievements.unavailable", lang)
    assert body == md_escape(expected)
    ((button,),) = keyboard.inline_keyboard
    assert button.callback_data == "ach:v:1:a:0"

    context = Mock(bot_data={"session_factory": session_factory})
    context.bot.send_message = AsyncMock()
    context.bot.send_photo = AsyncMock()
    await newyear_gallery.show_emblems(Mock(from_user=Mock(id=1)), context, [0])
    context.bot.send_message.assert_awaited_once_with(chat_id=1, text=expected)
    context.bot.send_photo.assert_not_awaited()


def test_locked_secret_never_reads_an_art_file(monkeypatch):
    secret = next(slot for slot in SLOTS if slot.definition.hidden)

    def forbidden(*_args, **_kwargs):
        pytest.fail("locked secret tried to open its image")

    monkeypatch.setattr(newyear_gallery.Image, "open", forbidden)
    tile = newyear_gallery._emblem(newyear_gallery._Entry(secret, [], 0))
    assert tile.size == (144, 144)
