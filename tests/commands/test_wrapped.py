from datetime import UTC, datetime
from io import BytesIO
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image
from telegram import Message, Update
from telegram.constants import ChatMemberStatus, ChatType
from telegram.ext import ContextTypes

from nani_pix_bot.commands import season_navigation, wrapped
from nani_pix_bot.commands.onboarding import start_command
from nani_pix_bot.models.enums import GameStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import settings
from nani_pix_bot.services.cards.render import CARD_SIZE


@pytest.fixture
def request_pair(session_factory):
    update = MagicMock()
    update.effective_chat.type = ChatType.PRIVATE
    update.effective_user.id = 7
    update.effective_user.username = None
    update.effective_user.full_name = "🌅" * 300
    update.message = MagicMock(spec=Message)
    update.effective_message = update.message
    update.callback_query = None
    update.message.reply_photo = AsyncMock()
    update.message.reply_text = AsyncMock()
    context = MagicMock()
    context.args = []
    context.bot.get_chat_member = AsyncMock(return_value=MagicMock(status=ChatMemberStatus.MEMBER))
    context.bot.send_photo = AsyncMock()
    context.bot.send_message = AsyncMock()
    context.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": -123,
        "game_topic_id": 9,
        "bot_username": "nani_example_bot",
        "season_entries": {"wrapped": wrapped.season_entry},
    }
    return cast(Update, update), cast(ContextTypes.DEFAULT_TYPE, context)


@pytest.mark.parametrize(
    ("lang", "heading", "played"),
    [
        ("en", "Nani Pix Wrapped 2026", "Games played"),
        ("ru", "Итоги 2026 года", "\u0412\u0441\u0435\u0433\u043e игр"),
    ],
)
async def test_member_gets_only_their_card(request_pair, session_factory, lang, heading, played):
    date = datetime(2026, 1, 1, tzinfo=UTC)
    with session_factory() as session:
        settings.set_language(session, lang)
        session.add_all(
            [
                Game(
                    starter_id=7,
                    status=GameStatus.UNSOLVED,
                    ended_at=date,
                    title_english="雪" * 255,
                ),
                Game(
                    starter_id=8,
                    status=GameStatus.UNSOLVED,
                    ended_at=date,
                    title_english="Other player's anime",
                ),
            ]
        )
        session.commit()
    update, context = request_pair
    await season_navigation._command("wrapped", update, context)
    update.message.reply_photo.assert_awaited_once()
    response = update.message.reply_photo.await_args.kwargs
    assert Image.open(BytesIO(response["photo"])).size == CARD_SIZE
    caption = response["caption"]
    assert heading in caption
    assert f"{played} · 1" in caption
    assert "Other player's anime" not in caption
    assert len(caption.encode("utf-16-le")) // 2 <= 1024
    context.bot.send_message.assert_not_awaited()
    context.bot.send_photo.assert_not_awaited()


@pytest.mark.parametrize("topic", [8, 9])
async def test_wrapped_group_command_only_links_from_the_game_topic(request_pair, topic):
    update, context = request_pair
    update.effective_chat.type = ChatType.SUPERGROUP
    update.effective_chat.id = -123
    update.effective_message.message_thread_id = topic
    await season_navigation._command("wrapped", update, context)
    update.message.reply_photo.assert_not_awaited()
    if topic == 9:
        markup = update.message.reply_text.await_args.kwargs["reply_markup"]
        ((button,),) = markup.inline_keyboard
        assert button.url == "https://t.me/nani_example_bot?start=ny27_wrapped"
    else:
        update.message.reply_text.assert_not_awaited()
    context.bot.get_chat_member.assert_not_awaited()


@pytest.mark.parametrize("outsider", [False, True])
async def test_target_arguments_and_outsiders_cannot_open_a_recap(request_pair, outsider):
    update, context = request_pair
    context.args = ["@somebody"] if not outsider else []
    if outsider:
        context.bot.get_chat_member.return_value.status = ChatMemberStatus.LEFT
    await season_navigation._command("wrapped", update, context)
    update.message.reply_photo.assert_not_awaited()
    update.message.reply_text.assert_awaited_once()


@pytest.mark.parametrize("payload", ["wrapped", "ny27_wrapped"])
async def test_wrapped_deep_link_opens_the_same_private_recap(request_pair, payload):
    update, context = request_pair
    context.args = [payload]
    await start_command(update, context)
    update.message.reply_photo.assert_awaited_once()


async def test_wrapped_inventory_tap_opens_recap_without_a_username(request_pair):
    update, context = request_pair
    context.bot_data.pop("bot_username")
    update.message = None
    query = update.callback_query = MagicMock(data="ny27:7:wrapped")
    query.from_user.id = 7
    query.answer = AsyncMock()
    await season_navigation._callback(update, context)
    query.answer.assert_awaited_once()
    update.effective_message.reply_photo.assert_awaited_once()
