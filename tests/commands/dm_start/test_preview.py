from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Update
from telegram.constants import ChatMemberStatus
from telegram.error import TimedOut
from telegram.ext import ContextTypes

from nani_pix_bot.commands.dm_start import _shared, clue_panel, preview, search
from nani_pix_bot.commands.dm_start.keyboards import (
    ANILIST_METHOD_CALLBACK_DATA,
    PREVIEW_ADD_SYNONYM_CALLBACK_DATA,
    PREVIEW_BOUNTY_BACK_CALLBACK_DATA,
    PREVIEW_BOUNTY_CALLBACK_DATA,
    PREVIEW_BOUNTY_PICK_PREFIX,
    PREVIEW_CHANGE_IMAGE_CALLBACK_DATA,
    PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA,
    PREVIEW_CHANGE_IMAGE_UPLOAD_CALLBACK_DATA,
    PREVIEW_CONFIRM_CALLBACK_DATA,
    PREVIEW_PIXEL_ALGORITHM_BACK_CALLBACK_DATA,
    PREVIEW_PIXEL_ALGORITHM_CALLBACK_DATA,
    PREVIEW_PIXEL_ALGORITHM_PICK_PREFIX,
    PREVIEW_RESEARCH_CALLBACK_DATA,
    PREVIEW_RETRY_PREFIX,
)
from nani_pix_bot.commands.helpers.log_scope import bind_update
from nani_pix_bot.models import ClueAuthorScreenshot
from nani_pix_bot.models.enums import (
    DEFAULT_ALGORITHM,
    ClueScreenshotMode,
    GameStatus,
    PixelAlgorithm,
    Provider,
    RevealEffect,
    RevealStatus,
    SetupStep,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.reveal_video import RevealVideo
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.clues import author_list
from nani_pix_bot.services.cosmetics import stage as stage_cosmetics
from nani_pix_bot.services.economy import bounty
from nani_pix_bot.services.pixelate import fingerprint
from nani_pix_bot.services.reveal import store as reveal_store
from nani_pix_bot.services.search import shikimori
from nani_pix_bot.services.search.anilist import AniListResult
from nani_pix_bot.services.settings import stage_config
from tests.conftest import LogLine
from tests.frames import frame_bytes

_FRIEREN = AniListResult(
    anilist_id=99,
    title_romaji="Sousou no Frieren",
    title_english="Frieren: Beyond Journey's End",
    title_native="葬送のフリーレン",
    synonyms=["Frieren"],
    year=2023,
)


def _make_context(session_factory, **extra_bot_data) -> MagicMock:
    context = MagicMock()
    context.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": 555,
        "game_topic_id": 7,
        **extra_bot_data,
    }
    context.bot.get_chat_member = AsyncMock(return_value=MagicMock(status=ChatMemberStatus.MEMBER))
    context.bot.send_message = AsyncMock()
    context.job_queue.get_jobs_by_name.return_value = []
    return context


def _make_callback_context(session_factory, **extra_bot_data) -> MagicMock:
    context = _make_context(
        session_factory, game_topic_id=7, search_client=MagicMock(), **extra_bot_data
    )
    context.bot.get_file = AsyncMock()
    context.bot.get_file.return_value.download_as_bytearray = AsyncMock(
        return_value=bytearray(b"original-bytes")
    )
    context.bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))
    context.bot.pin_chat_message = AsyncMock()
    context.bot.unpin_chat_message = AsyncMock()
    context.bot.send_media_group = AsyncMock()
    return context


def _make_text_update(
    *, user_id: int = 1, text: str = "frieren", full_name: str = "Starter Name"
) -> MagicMock:
    update = MagicMock()
    update.effective_user.id = user_id
    update.effective_user.full_name = full_name
    update.effective_chat.type = "private"
    update.message.text = text
    update.message.reply_text = AsyncMock()
    return update


def _make_preview_callback_update(
    *, data: str, user_id: int = 1, full_name: str = "Starter Name"
) -> MagicMock:
    update = MagicMock()
    update.callback_query.data = data
    update.callback_query.from_user.id = user_id
    update.callback_query.from_user.full_name = full_name
    update.callback_query.answer = AsyncMock()
    update.callback_query.edit_message_text = AsyncMock()
    return update


def _staged_setup_game(session_factory, *, starter_id: int = 1, **overrides) -> int:
    with session_factory() as session:
        session.add(Player(telegram_user_id=starter_id))
        session.commit()
        game = game_service.create_setup_game(
            session, starter_id=starter_id, original_image=b"file123"
        )
        game.source = Provider.ANILIST
        game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
        game.setup_step = SetupStep.CONFIRMING
        for key, value in overrides.items():
            setattr(game, key, value)
        session.commit()
        return game.id


async def test_preview_confirm_activates_and_posts_to_the_group(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    context.bot.send_photo.assert_awaited_once()
    _, kwargs = context.bot.send_photo.await_args
    assert kwargs["chat_id"] == 555
    assert kwargs["message_thread_id"] == 7
    assert "Starter Name" in kwargs["caption"]
    # Players should see the stakes up front: stage 1 of 5, and how many
    # wrong guesses that stage allows before the image clears.
    assert "1/5" in kwargs["caption"]
    with session_factory() as session:
        limit = stage_config.get_stage_config(
            session, game_service.STAGE_ORDER[0]
        ).wrong_guess_limit
    assert f"{limit}/{limit}" in kwargs["caption"]

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.status == GameStatus.ACTIVE

    # One run_once for the 2-day timeout, two more for the inactivity
    # nudge/auto-advance pair.
    assert context.job_queue.run_once.call_count == 3
    names = [call.kwargs["name"] for call in context.job_queue.run_once.call_args_list]
    assert preview.timeout_module.timeout_job_name(fetched.id) in names
    assert preview.timeout_module.inactivity_nudge_job_name(fetched.id) in names
    assert preview.timeout_module.inactivity_advance_job_name(fetched.id) in names
    context.job_queue.get_jobs_by_name.assert_any_call(
        preview.timeout_module.setup_abandon_job_name(fetched.id)
    )
    update.callback_query.edit_message_text.assert_awaited_once()


async def test_preview_confirm_reserves_the_reveal_slot_and_starts_the_pre_render_before_the_post(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    game_id = _staged_setup_game(session_factory)
    order: list[str] = []
    start = MagicMock(side_effect=lambda *_: order.append("pregenerate"))
    monkeypatch.setattr(preview.reveal, "start_pregeneration", start)
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)
    context.bot.send_photo = AsyncMock(
        side_effect=lambda **_: order.append("post") or MagicMock(message_id=999)
    )

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    start.assert_called_once_with(context.application, game_id)
    assert order == ["pregenerate", "post"]
    with session_factory() as session:
        slot = reveal_store.load(session)
        assert slot is not None
        assert slot.game_id == game_id
        assert slot.status == RevealStatus.PENDING
        assert slot.image_choice is None


async def test_preview_confirm_reserves_the_starters_equipped_transition(
    session_factory, equip_transition, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    monkeypatch.setattr(preview.reveal, "start_pregeneration", MagicMock())
    monkeypatch.setattr(reveal_store, "pick_effect", lambda: RevealEffect.GLITCH)
    _staged_setup_game(session_factory)
    with session_factory() as session:
        equip_transition(session, 1)
        session.commit()
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)
    context.bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    with session_factory() as session:
        slot = reveal_store.load(session)
        assert slot is not None
        assert slot.effect == RevealEffect.IRIS


async def test_preview_confirm_replaces_an_older_reveal_slot(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    monkeypatch.setattr(preview.reveal, "start_pregeneration", MagicMock())
    game_id = _staged_setup_game(session_factory)
    with session_factory() as session:
        reveal_store.reserve(session, game_id - 1000, RevealEffect.IRIS, "a")
        session.commit()
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    with session_factory() as session:
        assert session.query(RevealVideo).count() == 1
        slot = reveal_store.load(session)
        assert slot is not None
        assert slot.game_id == game_id
        assert slot.image_choice is None


async def test_preview_confirm_shows_and_pays_the_prompt_start_bonus(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory, turn_received_at=datetime.now(UTC) - timedelta(minutes=5))
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    assert "+10" in context.bot.send_photo.await_args.kwargs["caption"]
    with session_factory() as session:
        starter = session.get(Player, 1)
        assert starter is not None
        assert (
            starter.currency == 10
        )  # the helper creates the Player directly, so no starting grant


async def test_preview_confirm_activates_the_game_even_when_the_group_post_times_out(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    context = _make_callback_context(session_factory)
    context.bot.send_photo = AsyncMock(side_effect=TimedOut())

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.status == GameStatus.ACTIVE


async def test_preview_change_image_awaits_a_new_photo_for_a_genuine_upload(
    session_factory,
) -> None:
    """screenshot_source is unset — a genuine upload — so "Change image"
    behaves exactly as before ticket 9: straight to asking for a photo,
    no branching keyboard."""
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=PREVIEW_CHANGE_IMAGE_CALLBACK_DATA, user_id=1)
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    update.callback_query.edit_message_text.assert_awaited_once()
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.AWAITING_PHOTO_CHANGE
        assert fetched.status == GameStatus.SETUP


async def test_preview_change_image_offers_a_choice_for_an_api_sourced_screenshot(
    session_factory,
) -> None:
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(data=PREVIEW_CHANGE_IMAGE_CALLBACK_DATA, user_id=1)
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    _, kwargs = update.callback_query.edit_message_text.await_args
    callbacks = [
        button.callback_data for row in kwargs["reply_markup"].inline_keyboard for button in row
    ]
    assert PREVIEW_CHANGE_IMAGE_UPLOAD_CALLBACK_DATA in callbacks
    assert PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA in callbacks
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.CONFIRMING  # unchanged — still deciding


async def test_preview_change_image_upload_awaits_a_new_photo(session_factory) -> None:
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(
        data=PREVIEW_CHANGE_IMAGE_UPLOAD_CALLBACK_DATA, user_id=1
    )
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    update.callback_query.edit_message_text.assert_awaited_once()
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.AWAITING_PHOTO_CHANGE


async def test_preview_change_image_pick_screenshot_resumes_the_gallery(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    urls = ["https://shikimori.io/x/0.jpg"]
    monkeypatch.setattr(shikimori, "screenshots", AsyncMock(return_value=urls))
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(
        data=PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA, user_id=1
    )
    context = _make_context(session_factory, search_client=MagicMock())
    context.bot.send_media_group = AsyncMock()

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    context.bot.send_media_group.assert_awaited_once()
    _, kwargs = context.bot.send_message.await_args
    callbacks = [b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert "screenshot_pick:shikimori:0" in callbacks
    assert any(c.startswith("screenshot_search_again:") for c in callbacks)
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_SCREENSHOT
        # This gallery always offers "Wrong anime? Search again", so a
        # typed correction has to route — which needs the picker column
        # set, not merely the image's provenance.
        assert fetched.screenshot_picker_provider == "shikimori"
    update.callback_query.edit_message_text.assert_awaited_once()


async def test_preview_change_image_pick_screenshot_commits_before_the_gallery_goes_out(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #156: the gallery's fetch and send happen after the picker state
    commits, so a send that blows up (cancelled, a bug) can't roll back
    a screen the starter may already be looking at."""
    monkeypatch.setattr(
        shikimori, "screenshots", AsyncMock(return_value=["https://shikimori.io/x/0.jpg"])
    )
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(
        data=PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA, user_id=1
    )
    context = _make_context(session_factory, search_client=MagicMock())
    context.bot.send_media_group = AsyncMock(side_effect=RuntimeError("send blew up"))

    with pytest.raises(RuntimeError, match="send blew up"):
        await preview.preview_callback_handler(
            cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
        )

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_SCREENSHOT
        assert fetched.screenshot_picker_provider == "shikimori"


async def test_preview_change_image_pick_screenshot_keeps_the_fallback_when_the_edit_times_out(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shikimori, "screenshots", AsyncMock(side_effect=RuntimeError("boom")))
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(
        data=PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA, user_id=1
    )
    context = _make_context(session_factory, search_client=MagicMock())
    update.callback_query.edit_message_text = AsyncMock(side_effect=TimedOut())

    with pytest.raises(TimedOut):
        await preview.preview_callback_handler(
            cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
        )

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_SCREENSHOT
        assert fetched.screenshot_picker_provider == "shikimori"


async def test_preview_change_image_pick_screenshot_reoffers_the_source_menu_when_it_is_stale(
    session_factory,
) -> None:
    """Regression: an older preview message's "pick a different
    screenshot" tapped after a "Re-search title" has already cleared the
    screenshot source used to render "Where should I get a screenshot
    from?" with no reply_markup at all — a SETUP game with nothing to
    tap, the dead end MECHANICS.md's "When a provider fails" rules out.
    There is no provider to blame here, so the menu goes out plain
    (nothing flagged), but it does go out."""
    # What a "Re-search title" leaves behind (clear_screenshot_selection):
    # no provider backing the image and no picker resolving anything —
    # while the older preview message's own buttons are still tappable.
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(
        data=PREVIEW_CHANGE_IMAGE_PICK_SCREENSHOT_CALLBACK_DATA, user_id=1
    )
    context = _make_context(session_factory, search_client=MagicMock())
    context.bot.send_media_group = AsyncMock()

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    context.bot.send_media_group.assert_not_awaited()  # no gallery to resume
    update.callback_query.edit_message_text.assert_awaited_once()
    _, kwargs = update.callback_query.edit_message_text.await_args
    callbacks = [b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert callbacks == [
        "screenshot_source:shikimori",
        "screenshot_source:tenrai",
        "screenshot_source:tmdb",
        "screenshot:upload",
        "repick:anime",
    ]
    # Nothing failed, so no provider wears the ⚠️ mark.
    labels = [b.text for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert not any(label.startswith("⚠️") for label in labels)
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_SCREENSHOT
        # The plain source menu resolves nothing yet, and this path
        # arms nothing either — a typed message here is not a
        # cross-search query.
        assert fetched.screenshot_picker_provider is None


async def test_preview_research_returns_to_the_method_keyboard(session_factory) -> None:
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=PREVIEW_RESEARCH_CALLBACK_DATA, user_id=1)
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    _, kwargs = update.callback_query.edit_message_text.await_args
    callbacks = [
        button.callback_data for row in kwargs["reply_markup"].inline_keyboard for button in row
    ]
    assert ANILIST_METHOD_CALLBACK_DATA in callbacks
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_METHOD
        assert fetched.original_image == b"file123"  # a genuine upload is preserved


async def test_preview_research_clears_an_api_sourced_screenshot(session_factory) -> None:
    _staged_setup_game(session_factory, screenshot_source="shikimori", shikimori_id=52991)
    update = _make_preview_callback_update(data=PREVIEW_RESEARCH_CALLBACK_DATA, user_id=1)
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.PICKING_METHOD
        assert fetched.original_image is None
        assert fetched.screenshot_source is None
        assert fetched.screenshot_picker_provider is None
        assert fetched.shikimori_id is None


async def test_preview_add_synonym_awaits_a_synonym_message(session_factory) -> None:
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=PREVIEW_ADD_SYNONYM_CALLBACK_DATA, user_id=1)
    context = _make_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    update.callback_query.edit_message_text.assert_awaited_once()
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.AWAITING_SYNONYM


async def test_search_text_handler_appends_a_synonym_and_reshows_the_preview(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    with session_factory() as session:
        game = session.query(Game).filter_by(starter_id=1).one()
        game.setup_step = SetupStep.AWAITING_SYNONYM
        session.commit()

    update = _make_text_update(user_id=1, text="Frieren at the Funeral")
    context = _make_callback_context(session_factory)

    await search.search_text_handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    context.bot.send_media_group.assert_awaited_once()
    _, kwargs = context.bot.send_media_group.await_args
    assert kwargs["chat_id"] == 1
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.synonyms == ["Frieren", "Frieren at the Funeral"]
        assert fetched.setup_step == SetupStep.CONFIRMING


@pytest.mark.parametrize(
    ("lang", "label"), [("en", "Retry preview"), ("ru", "Повторить предпросмотр")]
)
async def test_search_text_handler_keeps_the_appended_synonym_when_the_album_times_out(
    session_factory, monkeypatch: pytest.MonkeyPatch, lang: str, label: str
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    with session_factory() as session:
        game = session.query(Game).filter_by(starter_id=1).one()
        game.setup_step = SetupStep.AWAITING_SYNONYM
        settings.set_language(session, lang)
        session.commit()

    update = _make_text_update(user_id=1, text="Frieren at the Funeral")
    context = _make_callback_context(session_factory)
    context.bot.send_media_group = AsyncMock(side_effect=TimedOut())

    await search.search_text_handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    context.bot.send_media_group.assert_awaited_once()
    assert context.bot.send_media_group.await_args_list[0].kwargs["read_timeout"] == 30
    context.bot.send_message.assert_awaited_once()
    sent = context.bot.send_message.await_args.kwargs
    assert sent["chat_id"] == 1
    assert sent["text"] == i18n.t("dm_start.preview_album_timeout", lang)
    buttons = {
        button.callback_data: button.text
        for row in sent["reply_markup"].inline_keyboard
        for button in row
    }
    assert buttons[_retry_data(context)] == label
    assert PREVIEW_CONFIRM_CALLBACK_DATA in buttons
    assert PREVIEW_ADD_SYNONYM_CALLBACK_DATA in buttons

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.synonyms == ["Frieren", "Frieren at the Funeral"]
        assert fetched.setup_step == SetupStep.CONFIRMING


def _retry_data(context: MagicMock) -> str:
    markup = context.bot.send_message.await_args.kwargs["reply_markup"]
    return next(
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data.startswith(PREVIEW_RETRY_PREFIX)
    )


async def _tap_retry(context: MagicMock, data: str, *, user_id: int = 1, chat_id: int = 1):
    update = _make_preview_callback_update(data=data, user_id=user_id)
    update.callback_query.message.chat.type = "private"
    update.callback_query.message.chat.id = chat_id
    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )
    return update.callback_query.answer


async def test_preview_retry_rerenders_saved_setup_and_issues_a_new_button_after_timeout(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    pixelate = MagicMock(return_value=b"pixelated")
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", pixelate)
    game_id = _staged_setup_game(
        session_factory, pixel_algorithm=PixelAlgorithm.BOX, numbers_matter=True
    )
    context = _make_callback_context(session_factory)
    context.bot.send_media_group.side_effect = [TimedOut(), TimedOut(), []]
    with session_factory() as session:
        album = _shared._stage_preview(session, session.get(Game, game_id), "en")
        session.commit()
    await _shared._post_preview_album(context, album, "en")
    first = _retry_data(context)
    assert context.bot.send_media_group.await_count == 1

    await _tap_retry(context, first)
    second = _retry_data(context)
    assert second != first
    assert context.bot.send_media_group.await_count == 2
    old_answer = await _tap_retry(context, first)
    old_answer.assert_awaited_once_with(
        i18n.t("dm_start.preview_retry_stale", "en"), show_alert=True
    )
    assert context.bot.send_media_group.await_count == 2

    await _tap_retry(context, second)
    await _tap_retry(context, second)
    assert context.bot.send_media_group.await_count == 3
    assert context.bot.send_message.await_count == 3
    sent = context.bot.send_message.await_args.kwargs
    assert sent["text"] == i18n.t("dm_start.preview_confirm_prompt", "en")
    assert all(
        not button.callback_data.startswith(PREVIEW_RETRY_PREFIX)
        for row in sent["reply_markup"].inline_keyboard
        for button in row
    )
    assert pixelate.call_count == 15
    assert all(call.args[0] == b"file123" for call in pixelate.call_args_list)
    assert all(call.args[2] == PixelAlgorithm.BOX for call in pixelate.call_args_list)
    with session_factory() as session:
        game = session.get(Game, game_id)
        assert game.status == GameStatus.SETUP
        assert game.setup_step == SetupStep.CONFIRMING
        assert game.original_image == b"file123"
        assert game.synonyms == ["Frieren"]
        assert game.pixel_algorithm == PixelAlgorithm.BOX
        assert game.numbers_matter is True


@pytest.mark.parametrize("stale", ["starter", "chat", "step", "game"])
async def test_preview_retry_checks_private_starter_and_current_confirming_game(
    session_factory, monkeypatch: pytest.MonkeyPatch, stale: str
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    game_id = _staged_setup_game(session_factory)
    context = _make_callback_context(session_factory)
    context.bot.send_media_group.side_effect = TimedOut()
    with session_factory() as session:
        game = session.get(Game, game_id)
        album = _shared._stage_preview(session, game, "en")
        if stale == "step":
            game.setup_step = SetupStep.AWAITING_SYNONYM
        if stale == "game":
            game.id += 1
        session.commit()
    await _shared._post_preview_album(context, album, "en")

    user_id = 2 if stale == "starter" else 1
    chat_id = 2 if stale == "chat" else user_id
    answer = await _tap_retry(context, _retry_data(context), user_id=user_id, chat_id=chat_id)

    answer.assert_awaited_once()
    context.bot.send_media_group.assert_awaited_once()
    context.bot.send_message.assert_awaited_once()


async def test_search_text_handler_rejects_a_blank_extra_synonym(session_factory) -> None:
    _staged_setup_game(session_factory)
    with session_factory() as session:
        game = session.query(Game).filter_by(starter_id=1).one()
        game.setup_step = SetupStep.AWAITING_SYNONYM
        session.commit()

    update = _make_text_update(user_id=1, text="   ")
    context = _make_callback_context(session_factory)

    await search.search_text_handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    context.bot.send_photo.assert_not_awaited()
    update.message.reply_text.assert_awaited_once()
    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == SetupStep.AWAITING_SYNONYM


async def test_search_text_handler_ignores_text_while_confirming(session_factory) -> None:
    _staged_setup_game(session_factory)
    update = _make_text_update(user_id=1, text="whatever")
    context = _make_callback_context(session_factory)

    await search.search_text_handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    update.message.reply_text.assert_not_awaited()
    context.bot.send_photo.assert_not_awaited()


async def test_search_text_handler_ignores_text_while_awaiting_a_photo_change(
    session_factory,
) -> None:
    _staged_setup_game(session_factory)
    with session_factory() as session:
        game = session.query(Game).filter_by(starter_id=1).one()
        game.setup_step = SetupStep.AWAITING_PHOTO_CHANGE
        session.commit()

    update = _make_text_update(user_id=1, text="whatever")
    context = _make_callback_context(session_factory)

    await search.search_text_handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    update.message.reply_text.assert_not_awaited()
    context.bot.send_photo.assert_not_awaited()


async def _run_preview_callback(session_factory, data: str) -> MagicMock:
    update = _make_preview_callback_update(data=data)
    context = _make_callback_context(session_factory)
    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )
    return update


def _stored_algorithm(session_factory) -> PixelAlgorithm:
    with session_factory() as session:
        game = session.query(Game).one()
        return game.pixel_algorithm


async def test_a_new_game_starts_on_the_default_algorithm(session_factory) -> None:
    _staged_setup_game(session_factory)

    assert _stored_algorithm(session_factory) is DEFAULT_ALGORITHM


async def test_pixel_algorithm_button_opens_the_submenu(session_factory) -> None:
    _staged_setup_game(session_factory)

    update = await _run_preview_callback(session_factory, PREVIEW_PIXEL_ALGORITHM_CALLBACK_DATA)

    kwargs = update.callback_query.edit_message_text.call_args.kwargs
    callbacks = [
        str(button.callback_data)
        for row in kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert f"{PREVIEW_PIXEL_ALGORITHM_PICK_PREFIX}median" in callbacks
    assert PREVIEW_PIXEL_ALGORITHM_BACK_CALLBACK_DATA in callbacks
    # Every algorithm's one-line description is in the body text, not on
    # the buttons — including the warning on the discouraged one.
    assert "not recommended" in kwargs["text"]


async def test_picking_an_algorithm_stores_it_and_reshows_the_preview(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)

    update = await _run_preview_callback(
        session_factory, f"{PREVIEW_PIXEL_ALGORITHM_PICK_PREFIX}lanczos"
    )

    assert _stored_algorithm(session_factory) is PixelAlgorithm.LANCZOS
    # The submenu message loses its keyboard; the fresh preview arrives as
    # a new album plus a new button message.
    assert "reply_markup" not in update.callback_query.edit_message_text.call_args.kwargs


async def test_picking_an_algorithm_reflects_it_in_the_new_preview_keyboard(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    update = _make_preview_callback_update(data=f"{PREVIEW_PIXEL_ALGORITHM_PICK_PREFIX}box")
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    markup = context.bot.send_message.call_args.kwargs["reply_markup"]
    assert any("Box" in row[0].text for row in markup.inline_keyboard)


async def test_an_unknown_algorithm_value_is_ignored(session_factory) -> None:
    """Callback data is client-supplied and this branch matches on prefix
    only, so the segment after it is an arbitrary string."""
    _staged_setup_game(session_factory)

    await _run_preview_callback(
        session_factory, f"{PREVIEW_PIXEL_ALGORITHM_PICK_PREFIX}not-an-algorithm"
    )

    assert _stored_algorithm(session_factory) is DEFAULT_ALGORITHM


async def test_back_returns_to_the_preview_buttons(session_factory) -> None:
    _staged_setup_game(session_factory, pixel_algorithm=PixelAlgorithm.MODE)

    update = await _run_preview_callback(
        session_factory, PREVIEW_PIXEL_ALGORITHM_BACK_CALLBACK_DATA
    )

    kwargs = update.callback_query.edit_message_text.call_args.kwargs
    callbacks = [
        str(button.callback_data)
        for row in kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert PREVIEW_CONFIRM_CALLBACK_DATA in callbacks
    # Nothing was changed by opening and dismissing the submenu.
    assert _stored_algorithm(session_factory) is PixelAlgorithm.MODE


def _callbacks(update: MagicMock) -> list[str]:
    markup = update.callback_query.edit_message_text.call_args.kwargs["reply_markup"]
    return [str(button.callback_data) for row in markup.inline_keyboard for button in row]


def _fund_setter(session_factory, amount: int) -> None:
    with session_factory() as session:
        session.get(Player, 1).currency = amount
        session.commit()


def _setter_state(session_factory) -> tuple[int, int]:
    with session_factory() as session:
        game = session.query(Game).one()
        return session.get(Player, 1).currency, bounty.pot_balance(session, game.id)


async def test_preview_keyboard_has_the_bounty_button(session_factory) -> None:
    _staged_setup_game(session_factory)

    update = await _run_preview_callback(
        session_factory, PREVIEW_PIXEL_ALGORITHM_BACK_CALLBACK_DATA
    )

    assert PREVIEW_BOUNTY_CALLBACK_DATA in _callbacks(update)


async def test_bounty_button_offers_only_affordable_presets(session_factory) -> None:
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 60)

    update = await _run_preview_callback(session_factory, PREVIEW_BOUNTY_CALLBACK_DATA)

    callbacks = _callbacks(update)
    assert f"{PREVIEW_BOUNTY_PICK_PREFIX}30" in callbacks
    assert f"{PREVIEW_BOUNTY_PICK_PREFIX}60" in callbacks
    assert f"{PREVIEW_BOUNTY_PICK_PREFIX}100" not in callbacks
    assert PREVIEW_BOUNTY_BACK_CALLBACK_DATA in callbacks
    assert "60" in update.callback_query.edit_message_text.call_args.kwargs["text"]


async def test_bounty_button_with_a_low_balance_offers_no_presets(session_factory) -> None:
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 29)

    update = await _run_preview_callback(session_factory, PREVIEW_BOUNTY_CALLBACK_DATA)

    assert _callbacks(update) == [PREVIEW_BOUNTY_BACK_CALLBACK_DATA]
    assert "enough pixels" in update.callback_query.edit_message_text.call_args.kwargs["text"]


async def test_picking_a_bounty_charges_the_setter_and_grows_the_pot(session_factory) -> None:
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 200)

    await _run_preview_callback(session_factory, f"{PREVIEW_BOUNTY_PICK_PREFIX}60")
    update = await _run_preview_callback(session_factory, f"{PREVIEW_BOUNTY_PICK_PREFIX}30")

    assert _setter_state(session_factory) == (110, 90)
    text = update.callback_query.edit_message_text.call_args.kwargs["text"]
    assert "90" in text
    assert "110" in text
    update.callback_query.answer.assert_awaited_once_with()


async def test_a_forged_bounty_amount_charges_nothing(session_factory) -> None:
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 100)

    for forged in ("7", "-10", "abc", "1000"):
        update = await _run_preview_callback(
            session_factory, f"{PREVIEW_BOUNTY_PICK_PREFIX}{forged}"
        )
        update.callback_query.edit_message_text.assert_not_awaited()

    assert _setter_state(session_factory) == (100, 0)


async def test_a_refused_bounty_alerts_and_charges_nothing(session_factory) -> None:
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 5)

    update = await _run_preview_callback(session_factory, f"{PREVIEW_BOUNTY_PICK_PREFIX}30")

    update.callback_query.answer.assert_awaited_once()
    assert update.callback_query.answer.call_args.kwargs["show_alert"] is True
    assert _setter_state(session_factory) == (5, 0)


async def test_bounty_back_returns_to_the_preview_buttons(session_factory) -> None:
    _staged_setup_game(session_factory)

    update = await _run_preview_callback(session_factory, PREVIEW_BOUNTY_BACK_CALLBACK_DATA)

    assert PREVIEW_CONFIRM_CALLBACK_DATA in _callbacks(update)


async def test_confirming_shows_the_bounty_in_the_game_start_caption(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    _staged_setup_game(session_factory)
    _fund_setter(session_factory, 100)
    await _run_preview_callback(session_factory, f"{PREVIEW_BOUNTY_PICK_PREFIX}60")
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA)
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    assert "Bounty: 60" in context.bot.send_photo.await_args.kwargs["caption"]


async def test_a_preview_tap_with_no_setup_row_logs_a_warning(
    session_factory, log_records: list[LogLine]
) -> None:
    """Issue #228: these taps used to `return` with no trace at all. No
    game to name, so the update's own log context names the tapper."""
    update = _make_preview_callback_update(data=PREVIEW_ADD_SYNONYM_CALLBACK_DATA, user_id=7)
    update.callback_query.from_user.username = "bob"
    update.effective_user = update.callback_query.from_user
    context = _make_callback_context(session_factory)  # no SETUP row at all
    await bind_update(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    [warning] = [line for line in log_records if line.level == "WARNING"]
    assert warning.extra["data"] == PREVIEW_ADD_SYNONYM_CALLBACK_DATA
    assert (warning.extra["user_id"], warning.extra["username"]) == (7, "bob")
    update.callback_query.edit_message_text.assert_not_awaited()


async def test_a_preview_button_logs_the_tap_at_info(
    session_factory, log_records: list[LogLine]
) -> None:
    game_id = _staged_setup_game(session_factory, starter_id=1)
    update = _make_preview_callback_update(data=PREVIEW_ADD_SYNONYM_CALLBACK_DATA, user_id=1)
    update.callback_query.from_user.username = "alice"
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    [line] = [
        r
        for r in log_records
        if r.level == "INFO" and r.message == "tapped Add a synonym on the preview"
    ]
    assert line.extra["game_id"] == game_id


@pytest.mark.parametrize(
    ("data", "overrides", "step"),
    [
        (PREVIEW_CHANGE_IMAGE_CALLBACK_DATA, {}, SetupStep.AWAITING_PHOTO_CHANGE),
        (
            PREVIEW_CHANGE_IMAGE_UPLOAD_CALLBACK_DATA,
            {"screenshot_source": "shikimori", "shikimori_id": 52991},
            SetupStep.AWAITING_PHOTO_CHANGE,
        ),
        (PREVIEW_RESEARCH_CALLBACK_DATA, {}, SetupStep.PICKING_METHOD),
        (PREVIEW_ADD_SYNONYM_CALLBACK_DATA, {}, SetupStep.AWAITING_SYNONYM),
    ],
)
async def test_a_preview_button_commits_its_step_before_editing_the_message(
    session_factory, data: str, overrides: dict, step: SetupStep
) -> None:
    """Issue #292: the edit goes out after the session commits, so a
    timeout on it — the new screen may well have landed — can't roll the
    step back."""
    _staged_setup_game(session_factory, **overrides)
    update = _make_preview_callback_update(data=data, user_id=1)
    update.callback_query.edit_message_text = AsyncMock(side_effect=TimedOut())
    context = _make_context(session_factory)

    with pytest.raises(TimedOut):
        await preview.preview_callback_handler(
            cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
        )

    with session_factory() as session:
        fetched = session.query(Game).filter_by(starter_id=1).one()
        assert fetched.setup_step == step


@pytest.mark.parametrize("step", [SetupStep.PICKING_METHOD, SetupStep.PICKING_SCREENSHOT])
async def test_a_confirm_left_on_an_old_preview_starts_nothing(
    session_factory, log_records, step: SetupStep
) -> None:
    """The setup moved off the preview (an old "↩ Pick a different anime"
    tapped elsewhere, #429): its Confirm must not post a game with no
    answer, it only drops the old preview's buttons."""
    game_id = _staged_setup_game(session_factory, setup_step=step)
    update = _make_preview_callback_update(data=PREVIEW_CONFIRM_CALLBACK_DATA, user_id=1)
    update.callback_query.edit_message_reply_markup = AsyncMock()
    context = _make_callback_context(session_factory)

    await preview.preview_callback_handler(
        cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)
    )

    context.bot.send_photo.assert_not_awaited()
    update.callback_query.edit_message_reply_markup.assert_awaited_once_with(reply_markup=None)
    with session_factory() as session:
        assert session.get(Game, game_id).status == GameStatus.SETUP
    assert any(r.level == "WARNING" and "Confirm" in r.message for r in log_records)


# --- Confirm and the author's clue screenshot list (issue #453) ---


def _clue_entry(session_factory, game_id: int, image: bytes) -> None:
    with session_factory() as session:
        session.add(
            ClueAuthorScreenshot(
                game_id=game_id, image=image, fingerprint=fingerprint.fingerprint(image)
            )
        )
        session.commit()


def _clue_entries(session_factory, game_id: int) -> list[ClueAuthorScreenshot]:
    with session_factory() as session:
        return author_list.entries(session, game_id)


def _game_row(session_factory, game_id: int) -> Game:
    with session_factory() as session:
        game = session.get(Game, game_id)
        assert game is not None
        return game


async def _confirm(session_factory, data: str = PREVIEW_CONFIRM_CALLBACK_DATA):
    update = _make_preview_callback_update(data=data, user_id=1)
    update.callback_query.edit_message_reply_markup = AsyncMock()
    context = _make_callback_context(session_factory)
    handler = (
        clue_panel.clue_panel_callback_handler
        if data.startswith("cluepanel:")
        else preview.preview_callback_handler
    )
    await handler(cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context))
    return update, context


async def test_change_image_keeps_list_drops_match_at_confirm(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    # The main image was changed to frame 5 after both entries were added.
    game_id = _staged_setup_game(
        session_factory,
        original_image=frame_bytes(5),
        clue_screenshot_mode=ClueScreenshotMode.BOTH,
    )
    _clue_entry(session_factory, game_id, frame_bytes(1))
    _clue_entry(session_factory, game_id, frame_bytes(5))

    _, context = await _confirm(session_factory)

    assert [e.fingerprint for e in _clue_entries(session_factory, game_id)] == [
        fingerprint.fingerprint(frame_bytes(1))
    ]
    assert _game_row(session_factory, game_id).status == GameStatus.ACTIVE
    context.bot.send_photo.assert_awaited_once()


async def test_confirm_empty_author_mode_warns(session_factory, log_records) -> None:
    game_id = _staged_setup_game(session_factory, clue_screenshot_mode=ClueScreenshotMode.AUTHOR)

    update, context = await _confirm(session_factory)

    kwargs = update.callback_query.edit_message_text.await_args.kwargs
    assert "Random mode" in kwargs["text"]
    data = [b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert data == ["cluepanel:start_random", "cluepanel:open"]
    game = _game_row(session_factory, game_id)
    assert game.status == GameStatus.SETUP
    assert game.clue_screenshot_mode == ClueScreenshotMode.AUTHOR
    context.bot.send_photo.assert_not_awaited()
    assert any(line.level == "INFO" and "empty" in line.message for line in log_records)


async def test_confirm_with_only_matching_entries_warns(session_factory) -> None:
    """The match is dropped first, so the list is empty by the time it is checked."""
    game_id = _staged_setup_game(
        session_factory,
        original_image=frame_bytes(5),
        clue_screenshot_mode=ClueScreenshotMode.BOTH,
    )
    _clue_entry(session_factory, game_id, frame_bytes(5))

    update, _ = await _confirm(session_factory)

    assert "Random mode" in update.callback_query.edit_message_text.await_args.kwargs["text"]
    assert _clue_entries(session_factory, game_id) == []


async def test_start_anyway_goes_live_random(
    session_factory, monkeypatch: pytest.MonkeyPatch, log_records
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    game_id = _staged_setup_game(session_factory, clue_screenshot_mode=ClueScreenshotMode.BOTH)

    _, context = await _confirm(session_factory, "cluepanel:start_random")

    game = _game_row(session_factory, game_id)
    assert game.status == GameStatus.ACTIVE
    assert game.clue_screenshot_mode == ClueScreenshotMode.RANDOM
    context.bot.send_photo.assert_awaited_once()
    assert any(line.level == "INFO" and "Start anyway" in line.message for line in log_records)


async def test_start_anyway_on_a_stale_warning_does_nothing(session_factory) -> None:
    game_id = _staged_setup_game(
        session_factory,
        clue_screenshot_mode=ClueScreenshotMode.BOTH,
        setup_step=SetupStep.PICKING_METHOD,
    )

    update, context = await _confirm(session_factory, "cluepanel:start_random")

    game = _game_row(session_factory, game_id)
    assert game.status == GameStatus.SETUP
    assert game.clue_screenshot_mode == ClueScreenshotMode.BOTH
    context.bot.send_photo.assert_not_awaited()
    update.callback_query.edit_message_reply_markup.assert_awaited_once_with(reply_markup=None)


async def test_add_screenshots_from_warning_opens_panel(session_factory) -> None:
    _staged_setup_game(session_factory, clue_screenshot_mode=ClueScreenshotMode.AUTHOR)
    await _confirm(session_factory)

    update, _ = await _confirm(session_factory, "cluepanel:open")

    kwargs = update.callback_query.edit_message_text.await_args.kwargs
    assert "0/10" in kwargs["text"]
    data = [b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row]
    assert "cluepanel:upload" in data


async def test_confirm_random_mode_unchanged(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stage_cosmetics.pixelate_service, "pixelate", lambda *_: b"pixelated")
    game_id = _staged_setup_game(session_factory)

    update, context = await _confirm(session_factory)

    assert _game_row(session_factory, game_id).status == GameStatus.ACTIVE
    context.bot.send_photo.assert_awaited_once()
    assert "Random mode" not in update.callback_query.edit_message_text.await_args.kwargs["text"]


def test_first_post_caption_carries_the_haunt_line(
    session, fake_runs, haunted_season, freeze_game_clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nani_pix_bot.services.seasons import haunting
    from tests.seasons_fixtures import FixedRng

    freeze_game_clock()
    monkeypatch.setattr(haunting, "_rng", lambda: FixedRng(randrange=0, choice=0))
    monkeypatch.setattr(stage_cosmetics, "stage_png", lambda *_a, **_k: b"x")
    session.add(Player(telegram_user_id=1))
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    post = preview._activate_and_stage_first_post(session, MagicMock(), game, "en", "Starter Name")
    assert "Kitsune illusion" in post.caption
    assert post.caption.index("Kitsune illusion") < post.caption.index(f"#{game.id}")
