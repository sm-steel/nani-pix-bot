"""Telegram views and pet pages for the live or archived clubroom."""

import asyncio
import re
from datetime import UTC, datetime

from loguru import logger
from telegram import InlineKeyboardMarkup, InputMediaPhoto, Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import outsider_refusal
from nani_pix_bot.commands.helpers import paging
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.rooms.clubroom import PETS_PER_PAGE
from nani_pix_bot.services.rooms.render import clubroom_image, load_asset

PREFIX = "c27:"
_PAGE = re.compile(rf"{PREFIX}([0-9]{{1,20}}):([0-9]{{1,9}})")


async def _refusal(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int) -> str | None:
    if is_private_chat(update):
        return await outsider_refusal(context, user_id, "/clubroom")
    return None


def _allowed_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    return is_private_chat(update) or is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    )


async def _view(
    context: ContextTypes.DEFAULT_TYPE, owner_id: int, page: int
) -> tuple[bytes | None, str, InlineKeyboardMarkup | None]:
    store = context.bot_data.get("clubroom")
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        scene = store.view(session, datetime.now(UTC)) if store is not None else None
    if scene is None:
        return None, i18n.t("clubroom.unavailable", lang), None
    total = len(scene.pets)
    page = paging.clamp_page(page, total=total, size=PETS_PER_PAGE)
    rows = paging.nav_row(
        lambda index: f"{PREFIX}{owner_id}:{index}",
        page,
        paging.page_count(total, PETS_PER_PAGE),
        lang,
    )
    image = await asyncio.to_thread(
        clubroom_image, scene, page, context.bot_data.get("room_assets", load_asset)
    )
    return image, scene.caption(lang), InlineKeyboardMarkup([rows]) if rows else None


async def clubroom_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/clubroom in the game topic or a group member's DM."""
    message, user = update.message, update.effective_user
    if message is None or user is None or not _allowed_chat(update, context):
        return
    if (refusal := await _refusal(update, context, user.id)) is not None:
        await message.reply_text(refusal)
        return
    await show_clubroom(message, context, user.id)


async def show_clubroom(
    message: Message, context: ContextTypes.DEFAULT_TYPE, viewer_id: int
) -> None:
    """Show an already-authorized clubroom destination."""
    image, caption, keyboard = await _view(context, viewer_id, 0)
    if image is None:
        await message.reply_text(caption)
    else:
        await message.reply_photo(image, caption=caption, reply_markup=keyboard)
    logger.info("opened the clubroom")


async def clubroom_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Turn the original viewer's clubroom pet page."""
    query = update.callback_query
    if query is None:
        return
    match = _PAGE.fullmatch(query.data or "")
    if match is None or int(match[1]) != query.from_user.id or not _allowed_chat(update, context):
        logger.warning("refused a clubroom page callback")
        await query.answer()
        return
    if (refusal := await _refusal(update, context, query.from_user.id)) is not None:
        await query.answer(refusal, show_alert=True)
        return
    page = int(match[2])
    image, caption, keyboard = await _view(context, query.from_user.id, page)
    await query.answer(caption if image is None else None)
    if image is not None:
        await query.edit_message_media(
            InputMediaPhoto(image, caption=caption), reply_markup=keyboard
        )
        logger.info("opened clubroom pet page {page}", page=page + 1)
