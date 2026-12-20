"""Owner-only companion and friendship commands and private replays."""

import re

from loguru import logger
from telegram import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from nani_pix_bot.commands import social_views as views
from nani_pix_bot.commands.achievements.common import dm_link, outsider_refusal
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.commands.social_actions import Action, Replay, activate, collection_menu
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.ny27_social.art import CompanionArt, frame_portrait, gallery_art

PREFIX = views.PREFIX
DESTINATIONS = views.DESTINATIONS
_CALLBACK = re.compile(r"ny-social:([0-9]{1,20}):([a-z_]+)(?::([a-z_]+))?(?::([1-5]))?")


async def open_menu(
    message: Message, context: ContextTypes.DEFAULT_TYPE, owner: int, view: str
) -> None:
    """Open the requested collection to a member from a command or deep link."""
    refusal = await outsider_refusal(context, owner, f"/{view}")
    if refusal is not None:
        await message.reply_text(refusal)
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        panel = collection_menu(session, owner, view, settings.get_language(session))
    logger.info("opened /{view}", view=view)
    await message.reply_text(panel.text, reply_markup=panel.keyboard)


async def social_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open a personal collection in DM or offer a link in the game topic."""
    message, user = update.message, update.effective_user
    if message is None or message.text is None or user is None:
        return
    view = message.text.split()[0].split("@")[0].removeprefix("/")
    if view not in DESTINATIONS:
        return
    if is_private_chat(update):
        await open_menu(message, context, user.id, view)
        return
    if not is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    ):
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
    url = dm_link(context, view)
    keys = (
        InlineKeyboardMarkup([[InlineKeyboardButton(i18n.t("social.open_dm", lang), url=url)]])
        if url
        else None
    )
    logger.info("offered private link for /{view}", view=view)
    await message.reply_text(i18n.t(f"social.{view}", lang), reply_markup=keys)


async def _reply(message: Message, replay: Replay) -> None:
    image = None
    if isinstance(replay.art, CompanionArt):
        image = gallery_art(replay.art, portrait=replay.portrait)
    elif replay.art is not None and replay.art.is_file():
        try:
            image = frame_portrait(replay.art) if replay.framed else replay.art.read_bytes()
        except OSError:
            logger.warning("could not read friendship art {asset}", asset=replay.art.name)
    if image is None:
        await message.reply_text(replay.text)
    else:
        await message.reply_photo(image, caption=replay.text)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reject forwarded, forged and stale social buttons before reading private content."""
    query = update.callback_query
    if query is None:
        return
    match = _CALLBACK.fullmatch(query.data) if isinstance(query.data, str) else None
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
    message = query.message
    if not (
        match
        and int(match[1]) == query.from_user.id
        and isinstance(message, Message)
        and is_private_chat(update)
    ):
        logger.warning("refused invalid social callback")
        await query.answer(i18n.t("social.unavailable", lang), show_alert=True)
        return
    owner = query.from_user.id
    refusal = await outsider_refusal(context, owner, "social collection")
    if refusal is not None:
        await query.answer(refusal, show_alert=True)
        return
    action = Action(match[2], match[3], int(match[4]) if match[4] else None)
    await _dispatch_callback(query, message, context, action, lang)


async def _dispatch_callback(
    query: CallbackQuery,
    message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    action: Action,
    lang: str,
) -> None:
    owner = query.from_user.id
    with session_scope(context.bot_data["session_factory"]) as session:
        players.get_or_create_player(session, owner, username=query.from_user.username)
        result = activate(session, owner, action, lang)
    if result is None:
        logger.warning("refused social action {action}", action=action.kind)
        await query.answer(i18n.t("social.unavailable", lang), show_alert=True)
        return
    logger.info("used social action {action}", action=action.kind, content=action.key)
    await query.answer()
    if isinstance(result, Replay):
        await _reply(message, result)
    else:
        try:
            await query.edit_message_text(result.text, reply_markup=result.keyboard)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).casefold():
                raise
