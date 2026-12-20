from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.error import Forbidden

from nani_pix_bot.commands import gifts
from nani_pix_bot.commands.helpers import ny27_rewards as ui
from nani_pix_bot.services.ny27_gift_store import GiftSent


@pytest.mark.asyncio
async def test_picker_reports_no_live_recipients(session_factory, monkeypatch):
    gift = SimpleNamespace(sender_id=101, recipient_id=None, season_id=9)
    monkeypatch.setattr(gifts, "get_envelope", lambda *_: gift)
    monkeypatch.setattr(gifts, "recipients", lambda *_: [202])
    monkeypatch.setattr(gifts, "is_group_member", AsyncMock(return_value=False))
    context = MagicMock(
        bot=object(),
        bot_data={"group_chat_id": -10, "session_factory": session_factory},
    )
    screen = await gifts._pick(context, 101, 1, 0, "RU")
    assert "нет других участников" in screen.text
    assert len(screen.rows) == 1


@pytest.mark.asyncio
async def test_notification_failure_preserves_the_sent_reply(session_factory, monkeypatch):
    monkeypatch.setattr(gifts, "is_group_member", AsyncMock(return_value=True))
    monkeypatch.setattr(gifts, "send", lambda *_, **__: GiftSent(202, changed=True))
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=Forbidden("no private chat")))
    context = MagicMock(
        bot=bot,
        bot_data={"group_chat_id": -10, "session_factory": session_factory},
    )
    screen = await gifts._dispatch(context, 101, gifts._Action("send", 1, 202))
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == 202
    assert screen.rows


@pytest.mark.asyncio
async def test_missing_gift_art_uses_the_same_caption(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "SEASON_ART_DIR", tmp_path)
    message = MagicMock(reply_text=AsyncMock(), reply_photo=AsyncMock())
    await ui.deliver(message, ui.Reply("Gift from the sender", art="gifts/opened.png"))
    message.reply_text.assert_awaited_once_with("Gift from the sender", reply_markup=None)
    message.reply_photo.assert_not_called()
