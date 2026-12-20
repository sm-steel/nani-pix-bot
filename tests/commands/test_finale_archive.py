from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import InaccessibleMessage, Message
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import Forbidden

from nani_pix_bot.commands import finale_archive, wrapped
from nani_pix_bot.commands.season_entries import SeasonEntry
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import settings
from nani_pix_bot.services.seasons import finale, progress


@pytest.fixture
def request_pair(session_factory):
    update = MagicMock()
    update.effective_chat.type = ChatType.PRIVATE
    update.callback_query.from_user.id = 7
    update.callback_query.answer = AsyncMock()
    update.callback_query.data = "nyf:7:1:postcard"
    message = MagicMock(spec=Message)
    message.reply_text = AsyncMock()
    message.reply_photo = AsyncMock()
    update.callback_query.message = message
    context = MagicMock()
    context.bot.get_chat_member = AsyncMock(return_value=MagicMock(status=ChatMemberStatus.MEMBER))
    context.bot.send_photo = AsyncMock()
    context.bot_data = {"session_factory": session_factory, "group_chat_id": -123}
    return update, context


def _archive(session_factory, lang):
    end = datetime(2027, 1, 10, 21, tzinfo=UTC)
    with session_factory() as session:
        settings.set_language(session, lang)
        session.add(
            SeasonSchedule(
                id=1,
                run_id=finale.RUN_ID,
                start_at=end - timedelta(days=14),
                end_at=end,
                ended_at=end,
                status=SeasonStatus.ENDED,
                created_by=7,
            )
        )
        session.flush()
        progress.snapshot(
            session,
            1,
            "finale_postcard",
            "7",
            {
                "name": "Frozen name",
                "friend": None,
                "equipped": {},
                "companion": {},
                "keepsake": None,
                "seal_plus": False,
                "played": 2,
                "hosted": 1,
                "won": 0,
            },
        )
        session.commit()


@pytest.mark.parametrize(
    ("lang", "title"), [("en", "One More Episode!"), ("ru", "Ещё одну серию!")]
)
async def test_failed_dm_delivery_preserves_the_postcard_for_private_retry(
    request_pair, session_factory, lang, title
):
    _archive(session_factory, lang)
    update, context = request_pair
    message = update.callback_query.message
    message.reply_photo.side_effect = [Forbidden("blocked"), None]
    await finale_archive.archive_callback(update, context)
    await finale_archive.archive_callback(update, context)
    first, second = message.reply_photo.await_args_list
    assert first.kwargs == second.kwargs
    assert title in second.kwargs["caption"]
    assert "Frozen name" in second.kwargs["caption"]
    context.bot.send_photo.assert_not_awaited()


@pytest.mark.parametrize("invalid", ["inaccessible", "forwarded", "group", "expired"])
async def test_finale_button_refuses_inaccessible_forwarded_and_group_messages(
    request_pair, invalid
):
    update, context = request_pair
    query = update.callback_query
    photo = query.message.reply_photo
    if invalid == "inaccessible":
        query.message = MagicMock(spec=InaccessibleMessage)
    elif invalid == "forwarded":
        query.from_user.id = 8
    elif invalid == "expired":
        query.data = object()
    else:
        update.effective_chat.type = ChatType.SUPERGROUP
    await finale_archive.archive_callback(update, context)
    assert query.answer.await_args.kwargs["show_alert"]
    photo.assert_not_awaited()
    context.bot.get_chat_member.assert_not_awaited()


async def test_archive_has_one_entry_for_each_wired_collection(
    request_pair, session_factory, monkeypatch
):
    _archive(session_factory, "en")
    update, context = request_pair
    update.callback_query.data = "nyf:7:1:archive"
    monkeypatch.setattr(finale_archive, "_available", lambda _context, view: True)
    context.bot_data["season_entries"] = {
        name: SeasonEntry(AsyncMock()) for name in ("friends", "trophies")
    }
    await finale_archive.archive_callback(update, context)
    message = update.callback_query.message
    markup = message.reply_text.await_args.kwargs["reply_markup"]
    routes = {button.callback_data for row in markup.inline_keyboard for button in row}
    direct = {f"nyf:7:1:{view}" for view in ("postcard", "marathon", "album", "clubroom")}
    assert routes == direct | {"ny27:7:trophies", "ny27:7:friends"}


@pytest.mark.parametrize("viewer", [7, 8])
async def test_wrapped_links_the_archive_and_only_the_viewers_card(
    request_pair, session_factory, viewer
):
    _archive(session_factory, "en")
    update, context = request_pair
    update.message = update.callback_query.message
    update.effective_message = update.message
    update.effective_user.id = viewer
    update.effective_user.username = "viewer"
    context.args = []
    context.bot_data["season_entries"] = {"friends": SeasonEntry(AsyncMock())}
    await wrapped.open_wrapped(update, context, viewer)
    keyboard = update.message.reply_photo.await_args.kwargs["reply_markup"]
    routes = {button.callback_data for row in keyboard.inline_keyboard for button in row}
    expected = {f"nyf:{viewer}:1:archive"}
    if viewer == 7:
        expected.add("nyf:7:1:postcard")
    assert routes == expected
