"""Telegram command, deep-link and keyboard routes for the season registry."""

from functools import partial

from loguru import logger
from telegram import InlineKeyboardMarkup, Message, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from nani_pix_bot.commands.achievements.common import outsider_refusal, resolve_owner
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.commands.season_entries import DESTINATIONS, entries, load
from nani_pix_bot.commands.season_links import (
    CALLBACK_PREFIX,
    START_PREFIX,
    dm_button,
    player_id,
    route,
)
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.player import Player
from nani_pix_bot.services import i18n, settings


def _lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    with session_scope(context.bot_data["session_factory"]) as session:
        return settings.get_language(session)


def _room_owner(context: ContextTypes.DEFAULT_TYPE, viewer_id: int, args: list[str]) -> int | None:
    with session_scope(context.bot_data["session_factory"]) as session:
        return resolve_owner(session, viewer_id, args)


def _target_exists(context: ContextTypes.DEFAULT_TYPE, viewer_id: int, target_id: int) -> bool:
    if target_id == viewer_id:
        return True
    with session_scope(context.bot_data["session_factory"]) as session:
        return session.get(Player, target_id) is not None


async def _open(
    update: Update, context: ContextTypes.DEFAULT_TYPE, name: str, target_id: int
) -> None:
    logger.info("opened /{destination}", destination=name, target_id=target_id)
    await entries(context)[name].open(update, context, target_id)


async def _private_route(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    viewer_id: int,
    destination: tuple[str, int] | None,
) -> None:
    query = update.callback_query
    message = update.effective_message
    if not isinstance(message, Message):
        if query is not None:
            logger.warning("refused a season tap on an inaccessible message")
            await query.answer(i18n.t("season_nav.unavailable", _lang(context)), show_alert=True)
        return
    refusal = await outsider_refusal(context, viewer_id, "season navigation")
    if refusal is None:
        refusal = _route_refusal(context, viewer_id, destination)
    if query is not None:
        await query.answer(text=refusal, show_alert=refusal is not None)
    elif refusal is not None:
        await message.reply_text(refusal)
    if refusal is None and destination is not None:
        name, target = destination
        if query is not None and entries(context)[name].message_only:
            await _redirect(message, context, name, None)
        else:
            await _open(update, context, name, target)


def _route_refusal(
    context: ContextTypes.DEFAULT_TYPE, viewer_id: int, route: tuple[str, int] | None
) -> str | None:
    if route is None or route[0] not in entries(context):
        logger.warning("refused an unavailable season destination")
        return i18n.t("season_nav.unavailable", _lang(context))
    if not _target_exists(context, viewer_id, route[1]):
        logger.warning("refused a season destination for an unknown player", target_id=route[1])
        return i18n.t("profile.gone", _lang(context))
    return None


async def _command(name: str, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    private = is_private_chat(update)
    if private or is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    ):
        await _direct(update, context, name, private=private)


async def _direct(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    name: str,
    *,
    private: bool,
) -> None:
    message, user = update.message, update.effective_user
    if message is None or user is None:
        return
    viewer_id = user.id
    if private and (refusal := await outsider_refusal(context, viewer_id, f"/{name}")):
        await message.reply_text(refusal)
        return
    if name not in entries(context):
        logger.warning("requested an unavailable season destination", destination=name)
        await message.reply_text(i18n.t("season_nav.unavailable", _lang(context)))
        return
    if private and name == "wrapped" and context.args:
        logger.warning("refused /wrapped with arguments")
        await message.reply_text(i18n.t("wrapped.self_only", _lang(context)))
        return
    args = (context.args or []) if name == "room" else []
    target = _room_owner(context, viewer_id, args) if args else viewer_id
    if target is None:
        logger.warning("asked for the /room of an unknown player")
        await message.reply_text(
            i18n.t("profile.unknown", _lang(context), username=args[0].lstrip("@"))
        )
    elif private:
        await _open(update, context, name, target)
    else:
        await _redirect(message, context, name, target if target != viewer_id else None)


async def _redirect(
    message: Message, context: ContextTypes.DEFAULT_TYPE, name: str, target: int | None
) -> None:
    lang = _lang(context)
    button = dm_button(context, name, lang, target)
    if button is None:
        logger.warning("could not link /{destination} without a bot username", destination=name)
        await message.reply_text(i18n.t("season_nav.dm_no_link", lang, command=name))
        return
    logger.info("linked /{destination} to DM from the game topic", destination=name)
    await message.reply_text(
        i18n.t("season_nav.dm", lang), reply_markup=InlineKeyboardMarkup([[button]])
    )


async def open_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Handle /start payloads reserved for the season registry."""
    args = context.args
    if not args or len(args) != 1:
        return False
    payload = args[0]
    if not payload.startswith(START_PREFIX) and payload not in entries(context):
        return False
    user = update.effective_user
    if user is not None and is_private_chat(update):
        destination = route(payload.removeprefix(START_PREFIX).split("_"), user.id)
        await _private_route(update, context, user.id, destination)
    return True


async def _callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or not isinstance(query.data, str):
        return
    raw_viewer, _, rest = query.data.removeprefix(CALLBACK_PREFIX).partition(":")
    viewer_id = query.from_user.id
    if not is_private_chat(update) or player_id(raw_viewer) != viewer_id:
        logger.warning("refused a season navigation tap outside its owner's DM")
        await query.answer(i18n.t("profile.not_yours", _lang(context)), show_alert=True)
        return
    await _private_route(update, context, viewer_id, route(rest.split(":"), viewer_id))


def register(application: Application) -> None:
    """Install commands, navigation callbacks and each feature's callbacks."""
    offered = load()
    application.bot_data["season_entries"] = offered
    for name in DESTINATIONS:
        application.add_handler(CommandHandler(name, partial(_command, name)))
    application.add_handler(CallbackQueryHandler(_callback, pattern=rf"^{CALLBACK_PREFIX}"))
    for entry in offered.values():
        application.add_handlers(entry.callbacks)
