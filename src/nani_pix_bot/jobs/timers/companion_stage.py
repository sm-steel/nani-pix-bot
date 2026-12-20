"""Refresh an existing stage photo when its host's companion reacts."""

from dataclasses import dataclass

from loguru import logger
from telegram import InputMediaPhoto, Message
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.db import session_scope
from nani_pix_bot.models.enums import GameStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import settings
from nani_pix_bot.services.cosmetics import stage
from nani_pix_bot.services.ny27_social import display
from nani_pix_bot.services.ny27_social.art import Pose, sprite
from nani_pix_bot.services.settings import stage_config

_CURRENT_STAGE = "companion_stage_photo"


@dataclass(frozen=True)
class StagePhoto:
    """The confirmed existing Telegram photo with its caption and clue-shop button."""

    message: Message
    reacted: bool = False


def remember(context: ContextTypes.DEFAULT_TYPE, message: Message | None) -> None:
    """Keep the one confirmed stage photo eligible for an in-place reaction."""
    if isinstance(message, Message):
        context.bot_data[_CURRENT_STAGE] = StagePhoto(message)
    else:
        context.bot_data.pop(_CURRENT_STAGE, None)


def _render(context: ContextTypes.DEFAULT_TYPE, game_id: int, message: Message) -> bytes | None:
    with session_scope(context.bot_data["session_factory"]) as session:
        if settings.get_pinned_message_id(session) != message.message_id:
            return None
        game = session.get(Game, game_id)
        if game is None or game.status is not GameStatus.ACTIVE or game.current_stage is None:
            return None
        look = display.host(session, game, Pose.CONFUSED)
        if look is None or sprite(look, (48, 48)) is None or game.original_image is None:
            return None
        width = stage_config.get_stage_config(session, game.current_stage).target_width
        return stage.stage_png(session, game, game.original_image, width)


async def confused(context: ContextTypes.DEFAULT_TYPE, game_id: int) -> None:
    """Edit a confirmed stage photo once without sending an extra guess message."""
    current = context.bot_data.get(_CURRENT_STAGE)
    if not isinstance(current, StagePhoto) or current.reacted:
        return
    message = current.message
    photo = _render(context, game_id, message)
    if photo is None:
        return
    context.bot_data[_CURRENT_STAGE] = StagePhoto(message, reacted=True)
    media = InputMediaPhoto(
        media=photo, caption=message.caption, caption_entities=message.caption_entities
    )
    try:
        await message.edit_media(media, reply_markup=message.reply_markup)
    except TelegramError:
        logger.opt(exception=True).warning(
            "could not update the companion reaction", game_id=game_id
        )
