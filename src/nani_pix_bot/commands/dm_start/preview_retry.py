"""Handle a starter's manual retry of an unconfirmed preview album."""

from telegram import CallbackQuery
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.commands.dm_start._shared import (
    _PREVIEW_RETRY_KEY,
    _build_preview_album,
    _post_preview_album,
)
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.enums import SetupStep
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n, settings


async def handle_retry(context: ContextTypes.DEFAULT_TYPE, query: CallbackQuery) -> None:
    """Spend the current retry button before starting another album upload."""
    user_id = query.from_user.id
    message = query.message
    if message is None or message.chat.type != ChatType.PRIVATE or message.chat.id != user_id:
        await query.answer()
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        game = game_service.get_setup_game_for_starter(session, user_id)
        ticket = context.bot_data.get(_PREVIEW_RETRY_KEY)
        album = (
            _build_preview_album(session, game, lang)
            if game is not None
            and game.setup_step == SetupStep.CONFIRMING
            and ticket == (game.id, query.data)
            else None
        )
    if album is None:
        await query.answer(i18n.t("dm_start.preview_retry_stale", lang), show_alert=True)
        return
    context.bot_data.pop(_PREVIEW_RETRY_KEY)
    try:
        await query.answer()
    except TelegramError:
        context.bot_data.setdefault(_PREVIEW_RETRY_KEY, ticket)
        raise
    await _post_preview_album(context, album, lang)
