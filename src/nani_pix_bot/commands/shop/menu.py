"""/shop and `/start shop` — the DM clue-shop menu. The group's stage
posts deep-link here (see jobs/timers/current_image.py's shop_link_url)."""

from loguru import logger
from sqlalchemy.orm import Session
from telegram import InlineKeyboardMarkup, Message, Update, User
from telegram.ext import ContextTypes

from nani_pix_bot.commands.helpers.membership import is_group_member
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.commands.shop.keyboards import shop_keyboard
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.enums import ClueKind, ConsumableKind, GameStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.seasons.definition import Modifier
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.clues import shop
from nani_pix_bot.services.cosmetics import consumables, ofuda
from nani_pix_bot.services.seasons import modifiers as season_modifiers


def render_shop(
    session: Session, game: Game, buyer: Player, lang: str
) -> tuple[str, InlineKeyboardMarkup | None]:
    """The shop menu text and keyboard for `buyer` in `game`. With nothing
    left to buy there is no keyboard (just the balance line plus a note),
    unless an Ofuda can be armed."""
    text = i18n.t("shop.menu", lang, balance=buyer.currency)
    if game.hard_mode and game.hard_mode_clue_discount:
        text += "\n" + i18n.t("shop.hard_mode_discount", lang, percent=game.hard_mode_clue_discount)
    season_run = season_modifiers.season_of(session, game)
    percent = season_run.modifiers.get(Modifier.CLUE_DISCOUNT_PCT) if season_run else None
    if season_run is not None and percent:
        text += "\n" + i18n.t(
            "shop.season_discount", lang, season=season_run.name(lang), percent=percent
        )
    offers = shop.offers(session, game, buyer, lang)
    held = 0
    if ofuda.refusal(session, game, buyer.telegram_user_id) is None:
        held = consumables.count(session, buyer.telegram_user_id, ConsumableKind.OFUDA)
    if not offers:
        text = f"{text}\n{i18n.t('shop.nothing_left', lang)}"
        return text, shop_keyboard([], game.id, lang, held) if held else None
    if any(offer.kind is ClueKind.RANDOM_LETTER for offer in offers):
        text += "\n" + i18n.t("shop.random_help", lang)
    tickets = consumables.count(session, buyer.telegram_user_id, ConsumableKind.CLUE_TICKET)
    if tickets:
        text += "\n" + i18n.t("shop.payment_help", lang, count=tickets)
    return text, shop_keyboard(offers, game.id, lang, held)


async def open_shop(message: Message, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    """Shared by `/shop` and `/start shop`: members only, and only while a
    round is ACTIVE (the setter can't shop for their own round)."""
    session_factory = context.bot_data["session_factory"]
    if not await is_group_member(context.bot, context.bot_data["group_chat_id"], user.id):
        with session_scope(session_factory) as session:
            lang = settings.get_language(session)
        logger.warning("shop refused: not a group member")
        await message.reply_text(i18n.t("dm_start.not_a_member", lang))
        return

    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        buyer = players.get_or_create_player(session, user.id, username=user.username)
        game = game_service.active_or_setup_game(session)
        if game is None or game.status != GameStatus.ACTIVE:
            logger.info("opened the shop with no active game")
            text, markup = i18n.t("shop.no_game", lang), None
        elif game.starter_id == user.id:
            logger.info("the setter opened the shop", game_id=game.id)
            text, markup = i18n.t("shop.setter", lang), None
        else:
            text, markup = render_shop(session, game, buyer, lang)
            logger.info(
                "opened the shop (balance {balance} 💠)", balance=buyer.currency, game_id=game.id
            )
    await message.reply_text(text, reply_markup=markup)


async def shop_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    user = update.effective_user
    if not is_private_chat(update) or message is None or user is None:
        return
    await open_shop(message, context, user)
