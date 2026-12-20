"""Open a room, visit another player and edit an owner's preview."""

import asyncio
import re
from dataclasses import replace

from loguru import logger
from telegram import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
    Update,
    User,
)
from telegram.constants import ChatType
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import dm_link, outsider_refusal, resolve_owner
from nani_pix_bot.commands.helpers import someone_else
from nani_pix_bot.commands.helpers.player_picker import PickerSpec
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.commands.rooms.editor import PREFIX, Editor
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.achievements import newyear_rooms
from nani_pix_bot.services.rooms.layout import EditError
from nani_pix_bot.services.rooms.render import load_asset, room_image

_STATE = "room_editor"
_PICKER = "r27p:"
_LINK = re.compile(r"room(?:_([A-Za-z0-9_]{1,32}))?")
_TAP = re.compile(rf"{PREFIX}([\w-]{{11}}):([A-Za-z0-9_]{{1,24}})")


async def _photo(context: ContextTypes.DEFAULT_TYPE, editor: Editor) -> bytes:
    layout = editor.view.room.layout if editor.draft is None else editor.draft
    return await asyncio.to_thread(
        room_image,
        layout,
        editor.view.asset_keys(),
        editor.view.pet,
        context.bot_data.get("room_assets", load_asset),
    )


def _language(context: ContextTypes.DEFAULT_TYPE) -> str:
    with session_scope(context.bot_data["session_factory"]) as session:
        return settings.get_language(session)


async def _visit(
    message: Message, context: ContextTypes.DEFAULT_TYPE, viewer_id: int, owner_id: int
) -> None:
    store = context.bot_data.get("rooms")
    if store is None:
        await message.reply_text(i18n.t("room.unavailable", _language(context)))
        return
    own = viewer_id == owner_id
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        name = players.display_name(session, owner_id)
        view = store.view(session, owner_id, lang, initialize=own)
    editor = Editor(view, lang)
    editor_rows = editor.rows() if own else []
    keyboard = InlineKeyboardMarkup(
        [*editor_rows, [someone_else.button(_PICKER, "profile", viewer_id, lang)]]
    )
    sent = await message.reply_photo(
        await _photo(context, editor),
        caption=editor.caption(name),
        reply_markup=keyboard,
    )
    if own and context.user_data is not None:
        context.user_data[_STATE] = replace(editor, message_id=sent.message_id)
    if not own:
        with session_scope(context.bot_data["session_factory"]) as session:
            newyear_rooms.on_visit(session, viewer_id, owner_id)
    logger.info("opened the room of {owner}", owner=name, owner_id=owner_id)


_VISITOR_PICKER = someone_else.SomeoneElse(PickerSpec(_PICKER, "/room"), "profile", _visit)


async def show_room(
    message: Message, context: ContextTypes.DEFAULT_TYPE, viewer: User, owner_id: int
) -> None:
    """Show an already-authorized room destination from season navigation."""
    with session_scope(context.bot_data["session_factory"]) as session:
        players.get_or_create_player(session, viewer.id, username=viewer.username)
    await _visit(message, context, viewer.id, owner_id)


async def visitor_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reuse the profile player picker for room visits."""
    if is_private_chat(update):
        await someone_else.callback(update, context, _VISITOR_PICKER)
    elif update.callback_query is not None:
        await update.callback_query.answer()


async def open_personal(
    message: Message, context: ContextTypes.DEFAULT_TYPE, user: User, args: list[str]
) -> None:
    """Open /room or its DM deep link after checking group membership."""
    refusal = await outsider_refusal(context, user.id, "/room")
    if refusal is not None:
        await message.reply_text(refusal)
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        players.get_or_create_player(session, user.id, username=user.username)
        owner_id = resolve_owner(session, user.id, args)
    if owner_id is None:
        logger.warning("requested a room for an unknown username")
        await message.reply_text(i18n.t("profile.unknown", lang, username=args[0].lstrip("@")))
        return
    await _visit(message, context, user.id, owner_id)


def deep_link_args(args: list[str] | None) -> list[str] | None:
    """Turn a personal room deep link into /room arguments."""
    if not args or len(args) != 1 or (match := _LINK.fullmatch(args[0])) is None:
        return None
    return [match[1]] if match[1] else []


async def room_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/room and /room @username. Group topic requests open in DM."""
    message, user = update.message, update.effective_user
    if message is None or user is None:
        return
    args = context.args or []
    if is_private_chat(update):
        await open_personal(message, context, user, args)
        return
    if not is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    ):
        return
    lang = _language(context)
    payload = f"room_{args[0].lstrip('@')}" if args else "room"
    if _LINK.fullmatch(payload) is None:
        await message.reply_text(i18n.t("profile.unknown", lang, username=args[0].lstrip("@")))
        return
    url = dm_link(context, payload)
    label = i18n.t("room.open_dm", lang)
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(label, url=url)]]) if url else None
    await message.reply_text(label if url else "/room", reply_markup=markup)
    logger.info("offered a private room link")


def _advance(context: ContextTypes.DEFAULT_TYPE, editor: Editor, action: str) -> tuple[Editor, str]:
    if action not in ("save", "cancel"):
        return editor.preview(action), ""
    actor = editor.view.room.owner_id
    store = context.bot_data["rooms"]
    with session_scope(context.bot_data["session_factory"]) as session:
        result = ""
        if action == "save" and editor.draft is not None:
            changed = store.save(session, actor, editor.view.room, editor.draft)
            result = "room.saved" if changed else "room.unchanged"
        view = store.view(session, actor, editor.lang)
    return editor.replace(view=view, draft=None, slot=None, page=0), result


async def room_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Apply a current room button in the owner's DM preview."""
    query = update.callback_query
    if query is None:
        return
    state = context.user_data or {}
    tap = _current_button(query, state.get(_STATE))
    if tap is None:
        logger.warning("refused an invalid or stale room callback")
        await query.answer(i18n.t("room.stale", _language(context)), show_alert=True)
        return
    if (refusal := await outsider_refusal(context, query.from_user.id, "/room")) is not None:
        await query.answer(refusal, show_alert=True)
        return
    editor, action = tap
    try:
        updated, result = _advance(context, editor, action)
    except EditError as error:
        key = {"duplicate": "room.duplicate", "stale": "room.stale"}.get(str(error), "room.invalid")
        logger.warning("refused room edit {action}: {reason}", action=action, reason=str(error))
        await query.answer(i18n.t(key, editor.lang), show_alert=True)
        return
    await query.answer(i18n.t(result, editor.lang) if result else None)
    await _update_photo(query, context, updated)
    state[_STATE] = updated
    logger.info("applied room action {action}", action=action)


def _current_button(query: CallbackQuery, editor: object) -> tuple[Editor, str] | None:
    message = query.message
    if not isinstance(message, Message) or message.chat.type != ChatType.PRIVATE:
        return None
    match = _TAP.fullmatch(query.data or "")
    if match is None or not isinstance(editor, Editor):
        return None
    if not editor.accepts(query.from_user.id, message.chat_id, message.message_id, match[1]):
        return None
    return (editor, match[2]) if editor.allows(match[2]) else None


async def _update_photo(
    query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, editor: Editor
) -> None:
    with session_scope(context.bot_data["session_factory"]) as session:
        owner_id = editor.view.room.owner_id
        name = players.display_name(session, owner_id)
        current = context.bot_data["rooms"].view(session, owner_id, editor.lang)
    render_editor = replace(editor, view=replace(editor.view, pet=current.pet))
    rows = editor.rows()
    if editor.draft is None:
        rows.append([someone_else.button(_PICKER, "profile", owner_id, editor.lang)])
    await query.edit_message_media(
        InputMediaPhoto(await _photo(context, render_editor), caption=editor.caption(name)),
        reply_markup=InlineKeyboardMarkup(rows),
    )
