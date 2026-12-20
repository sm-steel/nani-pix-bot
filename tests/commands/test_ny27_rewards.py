from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image, ImageChops
from telegram.error import Forbidden

from nani_pix_bot.commands import gifts
from nani_pix_bot.commands.helpers import ny27_rewards as ui
from nani_pix_bot.seasons import registry
from nani_pix_bot.services.ny27_gift_store import GiftOpened, GiftSent
from nani_pix_bot.services.ny27_gifts import GIFT_REWARDS, RUN_ID, GiftPrize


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


@pytest.mark.parametrize("lang", ["EN", "RU"])
def test_gift_prizes_resolve_to_registered_items_and_packaged_art(lang):
    root = ui.SEASON_ART_DIR / RUN_ID
    for reward in GIFT_REWARDS:
        assert registry.item(reward.item_id) is not None
        label, art = gifts._prize(reward.item_id, None, lang)
        assert label
        assert label != reward.item_id
        assert art == f"gifts/{reward.key}.png"
        with Image.open(root / art, formats=["PNG"]) as image:
            image.verify()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["EN", "RU"])
async def test_gift_screens_show_wrapping_sender_and_saved_number(session, monkeypatch, lang):
    gift = SimpleNamespace(recipient_id=101, opened_at=None)
    monkeypatch.setattr(gifts, "get_envelope", lambda *_: gift)
    monkeypatch.setattr(gifts.players, "display_name", lambda *_, **__: "Nani")
    opened = GiftOpened(202, GiftPrize("ornament", serial=42))
    monkeypatch.setattr(gifts, "open_received", lambda *_, **__: opened)
    message = MagicMock(reply_text=AsyncMock(), reply_photo=AsyncMock())

    await ui.deliver(message, gifts._wrapped(session, 101, 42, lang))
    wrapped = message.reply_photo.await_args.kwargs
    assert wrapped["photo"] == (ui.SEASON_ART_DIR / RUN_ID / "gifts/wrapped.png").read_bytes()
    assert "Nani" not in wrapped["caption"]

    gift.opened_at = True
    revealed = gifts._open(session, 101, 42, lang, detail=False)
    await ui.deliver(message, revealed)
    assert (
        message.reply_photo.await_args.kwargs["photo"]
        == (ui.SEASON_ART_DIR / RUN_ID / "gifts/opened.png").read_bytes()
    )
    assert "Nani" in revealed.text
    assert "42" in revealed.text
    assert revealed.rows[0][0].callback_data == "nyg:prize:42"

    detail = gifts._open(session, 101, 42, lang, detail=True)
    await ui.deliver(message, detail)
    photo = message.reply_photo.await_args.kwargs["photo"]
    path = ui.SEASON_ART_DIR / RUN_ID / "gifts/ornament.png"
    with Image.open(BytesIO(photo)) as numbered, Image.open(path) as blank:
        bounds = ImageChops.difference(numbered.convert("RGB"), blank.convert("RGB")).getbbox()
    assert bounds is not None
    assert 118 <= bounds[0] < bounds[2] <= 267
    assert 201 <= bounds[1] < bounds[3] <= 245
    assert photo != ui._read_art(path, 43)
    assert detail == gifts._open(session, 101, 42, lang, detail=True)
