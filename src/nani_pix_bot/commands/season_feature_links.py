"""Deep links published by New Year features."""

from telegram import Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements import newyear_gallery
from nani_pix_bot.commands.achievements.common import outsider_refusal
from nani_pix_bot.commands.season_entries import entries, optional_module
from nani_pix_bot.services.achievements.newyear_catalogue import GALLERY_PAYLOAD


async def open_feature_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Open published story, room and achievement links from the private /start handler."""
    message, user, args = update.message, update.effective_user, context.args
    if message is None or user is None or not args or len(args) != 1:
        return False
    payload = args[0]
    if payload == GALLERY_PAYLOAD:
        return await _achievements(message, context, user.id)
    if payload.startswith("ny_"):
        return await _story(message, context, user.id)
    if payload.startswith("room_"):
        return await _room(update, context)
    return False


async def _achievements(message: Message, context: ContextTypes.DEFAULT_TYPE, viewer: int) -> bool:
    refusal = await outsider_refusal(context, viewer, "season achievements deep link")
    if refusal is not None:
        await message.reply_text(refusal)
    else:
        await newyear_gallery.open_gallery(message, context, viewer)
    return True


async def _story(message: Message, context: ContextTypes.DEFAULT_TYPE, viewer: int) -> bool:
    archive = optional_module("nani_pix_bot.commands.newyear_archive_links")
    return False if archive is None else await archive.open_deep_link(message, context, viewer)


async def _room(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if "room" not in entries(context):
        return False
    personal = optional_module("nani_pix_bot.commands.rooms.personal")
    if personal is None or (args := personal.deep_link_args(context.args)) is None:
        return False
    await personal.open_personal(update.message, context, update.effective_user, args)
    return True
