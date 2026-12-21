from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from PIL import Image
from telegram import Message
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import TelegramError, TimedOut

from nani_pix_bot.commands import season_navigation
from nani_pix_bot.commands.rooms import personal, shared
from nani_pix_bot.commands.season_entries import load
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.achievements import newyear
from nani_pix_bot.services.rooms.catalogue import Slot
from nani_pix_bot.services.rooms.clubroom import ClubroomProgress, ParticipantPet, clubroom_scene
from nani_pix_bot.services.rooms.integration import ROOMS
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT, Room
from nani_pix_bot.services.rooms.render import SIZE
from nani_pix_bot.services.rooms.store import DisplayItem, RoomView

_ITEM = "old/album_card.01"


def _context(session_factory):
    context = MagicMock()
    context.args = []
    context.user_data = {}
    context.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": -42,
        "game_topic_id": 7,
        "bot_username": "nani",
        "room_assets": lambda _: None,
        "rooms": Mock(),
    }
    context.bot.get_chat_member = AsyncMock(return_value=Mock(status=ChatMemberStatus.MEMBER))
    return context


def _message():
    message = MagicMock(spec=Message)
    message.message_id = 123
    message.chat_id = 5
    message.chat.type = ChatType.PRIVATE
    message.reply_photo = AsyncMock(return_value=message)
    message.reply_text = AsyncMock()
    return message


def _tap(message, data, actor=5):
    query = Mock(message=message, from_user=Mock(id=actor), data=data)
    query.answer = AsyncMock()
    query.edit_message_media = AsyncMock()
    return Mock(callback_query=query, effective_chat=message.chat, effective_message=message)


def _button(markup, action):
    return next(
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data and button.callback_data.endswith(f":{action}")
    )


async def test_dm_preview_save_cancel_and_visitor_permissions(session_factory):
    context = _context(session_factory)
    store = context.bot_data["rooms"]
    poster = DisplayItem(Slot.POSTER_1, "Earlier card", "seasons/old/cards/01.webp")
    store.view.return_value = RoomView(Room.initial(5), {_ITEM: poster}, None)
    message = _message()
    await personal.show_room(message, context, Mock(id=5, username="owner"), 5)
    markup = message.reply_photo.await_args.kwargs["reply_markup"]
    edit = _button(markup, "edit")
    await personal.room_callback(_tap(message, edit, actor=6), context)
    store.save.assert_not_called()
    assert context.user_data["room_editor"].draft is None

    async def press(data):
        update = _tap(message, data)
        await personal.room_callback(update, context)
        return update.callback_query.edit_message_media.await_args.kwargs["reply_markup"]

    markup = await press(edit)
    await personal.room_callback(_tap(message, edit), context)
    markup = await press(_button(markup, "sposter_1"))
    markup = await press(_button(markup, "i1"))
    store.save.assert_not_called()
    markup = await press(_button(markup, "cancel"))
    store.save.assert_not_called()
    markup = await press(_button(markup, "edit"))
    markup = await press(_button(markup, "sposter_1"))
    markup = await press(_button(markup, "i1"))
    await press(_button(markup, "save"))
    assert store.save.call_args.args[1:] == (
        5,
        Room.initial(5),
        {**DEFAULT_LAYOUT, Slot.POSTER_1: _ITEM},
    )
    store.view.return_value = RoomView(Room.initial(5), {}, None)
    await personal.show_room(message, context, Mock(id=8, username=None), 5)
    visitor = message.reply_photo.await_args.kwargs["reply_markup"]
    assert all(
        button.callback_data.startswith("r27p:")
        for row in visitor.inline_keyboard
        for button in row
    )
    assert not store.view.call_args.kwargs["initialize"]


async def test_good_company_requires_three_distinct_delivered_room_visits(session_factory):
    with session_factory.begin() as session:
        now = datetime.now(UTC)
        season = SeasonSchedule(
            run_id="newyear_1",
            start_at=now,
            started_at=now,
            end_at=now + timedelta(days=1),
            status=SeasonStatus.ACTIVE,
            created_by=5,
        )
        session.add_all([season, *(Player(telegram_user_id=pid) for pid in (5, 6, 7, 8, 9))])
        session.flush()
        season_id = season.id
    context = _context(session_factory)
    context.bot_data["rooms"] = ROOMS
    message = _message()
    viewer = Mock(id=5, username="visitor")
    for owner in (5, 6, 6, 7):
        await personal.show_room(message, context, viewer, owner)
    message.reply_photo.side_effect = TelegramError("photo failed")
    with pytest.raises(TelegramError, match="photo failed"):
        await personal.show_room(message, context, viewer, 8)
    with session_factory() as session:
        assert newyear.progress_for(session, season_id, 5)["good_company"] == 2
        assert not newyear.grants_for(session, season_id, 5)
    message.reply_photo.side_effect = None
    await personal.show_room(message, context, viewer, 8)
    await personal.show_room(message, context, viewer, 8)
    with session_factory.begin() as session:
        assert [grant.key for grant in newyear.grants_for(session, season_id, 5)] == [
            "newyear_1.good_company"
        ]
        session.get_one(SeasonSchedule, season_id).status = SeasonStatus.ENDED
    await personal.show_room(message, context, viewer, 9)
    with session_factory() as session:
        assert newyear.progress_for(session, season_id, 5)["good_company"] == 3


async def test_room_links_from_group_and_refuses_dm_outsiders(session_factory):
    with session_factory.begin() as session:
        session.add(Player(telegram_user_id=8, username="Bob"))
    context = _context(session_factory)
    context.bot_data["season_entries"] = load()
    context.args = ["@Bob"]
    message = _message()
    message.message_thread_id = 7
    message.chat.type = ChatType.SUPERGROUP
    message.chat.id = -42
    update = Mock(
        message=message,
        effective_message=message,
        effective_chat=message.chat,
        effective_user=Mock(id=5, username="me"),
    )
    await season_navigation._command("room", update, context)
    keyboard = message.reply_text.await_args.kwargs["reply_markup"]
    assert keyboard.inline_keyboard[0][0].url == "https://t.me/nani?start=ny27_room_8"
    assert personal.deep_link_args(["room_Bob"]) == ["Bob"]
    message.chat.type = ChatType.PRIVATE
    context.bot.get_chat_member.return_value = Mock(status=ChatMemberStatus.LEFT)
    await season_navigation._command("room", update, context)
    context.bot_data["rooms"].view.assert_not_called()


async def test_shared_pagination_is_owner_bound(session_factory):
    context = _context(session_factory)
    pets = tuple(ParticipantPet(i, "mochi", "pet.png") for i in range(10))
    context.bot_data["clubroom"] = Mock()
    context.bot_data["clubroom"].view.return_value = clubroom_scene(
        ClubroomProgress(80, pets), date(2027, 1, 2)
    )
    context.bot_data["room_assets"] = lambda _: Image.new("RGBA", SIZE)
    message = _message()
    await shared.show_clubroom(message, context, 5)
    markup = message.reply_photo.await_args.kwargs["reply_markup"]
    advance = _button(markup, "1")
    other = _tap(message, advance, actor=6)
    await shared.clubroom_callback(other, context)
    other.callback_query.edit_message_media.assert_not_awaited()
    own = _tap(message, advance)
    await shared.clubroom_callback(own, context)
    own.callback_query.edit_message_media.assert_awaited_once()


async def test_clubroom_opens_in_the_game_topic_with_pagination(session_factory):
    context = _context(session_factory)
    context.bot_data["season_entries"] = load()
    context.bot_data["clubroom"] = Mock()
    pets = tuple(ParticipantPet(i, "mochi", "pet.png") for i in range(10))
    context.bot_data["clubroom"].view.return_value = clubroom_scene(
        ClubroomProgress(80, pets), date(2027, 1, 2)
    )
    context.bot_data["room_assets"] = lambda _: Image.new("RGBA", SIZE)
    message = _message()
    message.chat.type = ChatType.SUPERGROUP
    message.chat.id = -42
    message.message_thread_id = 7
    update = Mock(
        message=message,
        effective_message=message,
        effective_chat=message.chat,
        effective_user=Mock(id=5),
    )
    await season_navigation._command("clubroom", update, context)
    message.reply_photo.assert_awaited_once()
    message.reply_text.assert_not_awaited()
    markup = message.reply_photo.await_args.kwargs["reply_markup"]
    advance = _button(markup, "1")
    assert advance == "c27:5:1"
    tap = _tap(message, advance)
    await shared.clubroom_callback(tap, context)
    tap.callback_query.edit_message_media.assert_awaited_once()
    context.bot.get_chat_member.assert_not_awaited()

    message.message_thread_id = 8
    message.reply_photo.reset_mock()
    await season_navigation._command("clubroom", update, context)
    message.reply_photo.assert_not_awaited()
    message.reply_text.assert_not_awaited()


@pytest.mark.parametrize("delivered", [True, False])
async def test_room_timeout_accepts_visible_buttons_until_next_edit(session_factory, delivered):
    context = _context(session_factory)
    store = context.bot_data["rooms"]
    store.view.return_value = RoomView(Room.initial(5), {}, None)
    message = _message()
    await personal.show_room(message, context, Mock(id=5, username="owner"), 5)
    edit = _button(message.reply_photo.await_args.kwargs["reply_markup"], "edit")
    attempt = _tap(message, edit)
    attempt.callback_query.edit_message_media.side_effect = TimedOut()
    await personal.room_callback(attempt, context)
    preview = attempt.callback_query.edit_message_media.await_args.kwargs["reply_markup"]
    slot = _button(preview, "stable")
    foreign = _tap(message, slot, actor=6)
    await personal.room_callback(foreign, context)
    foreign.callback_query.edit_message_media.assert_not_awaited()
    retry = _tap(message, slot if delivered else edit)
    await personal.room_callback(retry, context)
    retry.callback_query.edit_message_media.assert_awaited_once()
    for data in (edit, slot):
        stale = _tap(message, data)
        await personal.room_callback(stale, context)
        stale.callback_query.edit_message_media.assert_not_awaited()
    store.save.assert_not_called()


@pytest.mark.parametrize("retry_save", [False, True])
async def test_room_timeout_after_save_keeps_committed_revision(session_factory, retry_save):
    context = _context(session_factory)
    store = context.bot_data["rooms"]
    poster = DisplayItem(Slot.POSTER_1, "Earlier card", "seasons/old/cards/01.webp")
    store.view.return_value = RoomView(Room.initial(5), {_ITEM: poster}, None)
    message = _message()
    await personal.show_room(message, context, Mock(id=5, username="owner"), 5)
    markup = message.reply_photo.await_args.kwargs["reply_markup"]

    async def press(action, *, simulate_timeout=False):
        nonlocal markup
        update = _tap(message, _button(markup, action))
        edit = update.callback_query.edit_message_media
        if simulate_timeout:
            edit.side_effect = TimedOut()
        await personal.room_callback(update, context)
        if not simulate_timeout:
            markup = edit.await_args.kwargs["reply_markup"]

    await press("edit")
    await press("sposter_1")
    await press("i1")
    saved = Room(5, 1, {**DEFAULT_LAYOUT, Slot.POSTER_1: _ITEM})
    store.view.return_value = RoomView(saved, {_ITEM: poster}, None)
    await press("save", simulate_timeout=True)
    if retry_save:
        await press("save")
        store.save.assert_called_once()
        await press("edit")
    await press("sposter_1")
    await press("i0")
    await press("save")
    assert store.save.call_count == 2
    assert store.save.call_args.args[1:] == (5, saved, DEFAULT_LAYOUT)
