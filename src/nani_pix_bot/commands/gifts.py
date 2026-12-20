"""Private mystery gift inventory, confirmation and reopening."""

from dataclasses import dataclass
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy.orm import Session
from telegram import Message, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.commands.helpers import ny27_rewards as ui
from nani_pix_bot.commands.helpers.membership import is_group_member
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.season_progress import SeasonGift
from nani_pix_bot.services import players, settings
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.ny27_gift_store import (
    GiftRefusal,
    GiftTarget,
    envelopes,
    get_envelope,
    next_milestone,
    open_received,
    recipients,
    send,
)
from nani_pix_bot.services.ny27_gifts import EXHAUSTED_COIN_AWARD, GIFT_REWARDS

PREFIX = "nyg:"


@dataclass(frozen=True)
class _Action:
    name: str
    gift_id: int
    value: int


def _back(lang: str) -> tuple[ui.Button, ...]:
    return (ui.button(t("ny27.back", lang), f"{PREFIX}list:0"),)


def _line(session: Session, player_id: int, gift: SeasonGift, lang: str) -> tuple[ui.Button, ...]:
    if gift.recipient_id is None:
        return (ui.button(t("gifts.owned", lang, id=gift.id), f"{PREFIX}pick:{gift.id}:0"),)
    if gift.recipient_id == player_id:
        key = "opened" if gift.opened_at else "received"
        return (ui.button(t(f"gifts.{key}", lang, id=gift.id), f"{PREFIX}wrapped:{gift.id}"),)
    name = players.display_name(session, gift.recipient_id, unmasked=True)
    return (ui.button(t("gifts.sent_to", lang, id=gift.id, name=name), f"{PREFIX}sent:{gift.id}"),)


def _menu(session: Session, player_id: int, lang: str, page: int) -> ui.Reply:
    gifts = envelopes(session, player_id)
    progress = next_milestone(session, player_id)
    text = t("gifts.title" if gifts else "gifts.empty", lang)
    if progress is not None:
        games, target = progress
        text += "\n" + t("gifts.progress", lang, games=games, target=target)
    if not gifts:
        return ui.Reply(text)
    page = min(page, (len(gifts) - 1) // ui.PAGE_SIZE)
    start = page * ui.PAGE_SIZE
    rows = tuple(
        _line(session, player_id, gift, lang) for gift in gifts[start : start + ui.PAGE_SIZE]
    )
    nav = ui.pager(len(gifts), page, f"{PREFIX}list:")
    return ui.Reply(text, rows + ((nav,) if nav else ()))


async def _pick(
    context: ContextTypes.DEFAULT_TYPE,
    player_id: int,
    gift_id: int,
    page: int,
    lang: str,
) -> ui.Reply:
    with session_scope(context.bot_data["session_factory"]) as session:
        gift = get_envelope(session, gift_id)
        if gift is None or gift.recipient_id is not None or gift.sender_id != player_id:
            return _refusal(GiftRefusal.UNAVAILABLE, lang)
        candidates = [
            (pid, players.display_name(session, pid, unmasked=True))
            for pid in recipients(session, gift.season_id, player_id)
        ]
    group_id = context.bot_data["group_chat_id"]
    eligible = [
        (pid, name) for pid, name in candidates if await is_group_member(context.bot, group_id, pid)
    ]
    if not eligible:
        return ui.Reply(t("gifts.no_recipients", lang), (_back(lang),))
    page = min(page, (len(eligible) - 1) // ui.PAGE_SIZE)
    start = page * ui.PAGE_SIZE
    rows = tuple(
        (ui.button(name, f"{PREFIX}confirm:{gift_id}:{pid}"),)
        for pid, name in eligible[start : start + ui.PAGE_SIZE]
    )
    nav = ui.pager(len(eligible), page, f"{PREFIX}pick:{gift_id}:")
    return ui.Reply(t("gifts.choose", lang), rows + ((nav,) if nav else ()) + (_back(lang),))


def _refusal(reason: GiftRefusal, lang: str) -> ui.Reply:
    logger.warning("refused a mystery gift action ({reason})", reason=reason.value)
    return ui.Reply(t(f"gifts.refusal.{reason.value}", lang), (_back(lang),))


def _confirm(session: Session, player_id: int, gift_id: int, target: int, lang: str) -> ui.Reply:
    gift = get_envelope(session, gift_id)
    if gift is None or gift.recipient_id is not None or gift.sender_id != player_id:
        return _refusal(GiftRefusal.UNAVAILABLE, lang)
    if target not in recipients(session, gift.season_id, player_id):
        return _refusal(GiftRefusal.RECIPIENT, lang)
    name = players.display_name(session, target, unmasked=True)
    yes = ui.button(t("gifts.send", lang), f"{PREFIX}send:{gift_id}:{target}")
    return ui.Reply(t("gifts.confirm", lang, name=name, id=gift_id), ((yes,), _back(lang)))


def _send(
    session: Session,
    player_id: int,
    gift_id: int,
    target: GiftTarget,
    lang: str,
) -> tuple[ui.Reply, int | None]:
    result = send(session, gift_id, player_id, target)
    if isinstance(result, GiftRefusal):
        return _refusal(result, lang), None
    name = players.display_name(session, result.recipient_id, unmasked=True)
    reply = ui.Reply(t("gifts.sent_to", lang, name=name, id=gift_id), (_back(lang),))
    return reply, result.recipient_id if result.changed else None


def _wrapped(session: Session, player_id: int, gift_id: int, lang: str) -> ui.Reply:
    gift = get_envelope(session, gift_id)
    if gift is None or gift.recipient_id != player_id:
        return _refusal(GiftRefusal.UNAVAILABLE, lang)
    label = "gifts.view" if gift.opened_at else "gifts.open"
    action = ui.button(t(label, lang), f"{PREFIX}open:{gift_id}")
    return ui.Reply(
        t("gifts.received", lang, id=gift_id), ((action,), _back(lang)), "gifts/wrapped.png"
    )


def _prize(key: str, serial: int | None, lang: str) -> tuple[str, str | None]:
    if key == "coins":
        return t("gifts.prize.coins", lang, amount=EXHAUSTED_COIN_AWARD), None
    if serial is not None:
        return t("gifts.prize.ornament", lang, serial=serial), "gifts/ornament.png"
    reward = next((reward for reward in GIFT_REWARDS if reward.item_id == key), None)
    if reward is None:
        return key, None
    return t(f"gifts.prize.{reward.key}", lang), reward.asset_key


def _open(session: Session, player_id: int, gift_id: int, lang: str, detail: bool) -> ui.Reply:
    if detail:
        gift = get_envelope(session, gift_id)
        if gift is None or gift.opened_at is None:
            return _refusal(GiftRefusal.UNAVAILABLE, lang)
    reward = open_received(session, gift_id, player_id, datetime.now(UTC))
    if isinstance(reward, GiftRefusal):
        return _refusal(reward, lang)
    sender = players.display_name(session, reward.sender_id, unmasked=True)
    prize, art = _prize(reward.prize.key, reward.prize.serial, lang)
    text = t("gifts.reveal", lang, sender=sender, prize=prize)
    if detail:
        return ui.Reply(text, (_back(lang),), art)
    view = ui.button(t("gifts.view_prize", lang), f"{PREFIX}prize:{gift_id}")
    return ui.Reply(text, ((view,), _back(lang)), "gifts/opened.png")


def _sent(session: Session, player_id: int, gift_id: int, lang: str) -> ui.Reply:
    gift = get_envelope(session, gift_id)
    if gift is None or gift.sender_id != player_id or gift.recipient_id is None:
        return _refusal(GiftRefusal.UNAVAILABLE, lang)
    name = players.display_name(session, gift.recipient_id, unmasked=True)
    return ui.Reply(t("gifts.sent_to", lang, name=name, id=gift_id), (_back(lang),))


async def open_menu(message: Message, context: ContextTypes.DEFAULT_TYPE, player_id: int) -> None:
    """Open the player's gifts in an authorized private chat."""
    with session_scope(context.bot_data["session_factory"]) as session:
        reply = _menu(session, player_id, settings.get_language(session), 0)
    logger.info("opened /gifts")
    await ui.deliver(message, reply)


async def gifts_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Enter the gifts inventory or offer its private-chat link."""
    message = update.effective_message
    if isinstance(message, Message) and await ui.open_privately(update, context, "gifts"):
        await open_menu(message, context, message.chat_id)


def _route(
    session: Session,
    player_id: int,
    action: _Action,
    lang: str,
) -> ui.Reply:
    if action.name == "confirm":
        return _confirm(session, player_id, action.gift_id, action.value, lang)
    if action.name in ("open", "prize"):
        return _open(session, player_id, action.gift_id, lang, action.name == "prize")
    if action.name == "list":
        return _menu(session, player_id, lang, action.gift_id)
    views = {"wrapped": _wrapped, "sent": _sent}
    view = views.get(action.name)
    return (
        _refusal(GiftRefusal.UNAVAILABLE, lang)
        if view is None
        else view(
            session,
            player_id,
            action.gift_id,
            lang,
        )
    )


async def _notify(context: ContextTypes.DEFAULT_TYPE, recipient_id: int, lang: str) -> None:
    try:
        await context.bot.send_message(recipient_id, t("gifts.notification", lang))
    except TelegramError:
        logger.opt(exception=True).warning(
            "could not notify {recipient_id} about a mystery gift",
            recipient_id=recipient_id,
        )


async def _dispatch(
    context: ContextTypes.DEFAULT_TYPE,
    player_id: int,
    action: _Action,
) -> ui.Reply:
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
    if action.name == "pick":
        return await _pick(context, player_id, action.gift_id, action.value, lang)
    if action.name != "send":
        with session_scope(context.bot_data["session_factory"]) as session:
            return _route(session, player_id, action, lang)
    member = action.value > 0 and await is_group_member(
        context.bot,
        context.bot_data["group_chat_id"],
        action.value,
    )
    with session_scope(context.bot_data["session_factory"]) as session:
        reply, notify_id = _send(
            session,
            player_id,
            action.gift_id,
            GiftTarget(action.value, member),
            lang,
        )
    if notify_id is not None:
        await _notify(context, notify_id, lang)
    return reply


async def gifts_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Validate a private gift tap before reading or modifying its envelope."""
    query = update.callback_query
    message = update.effective_message
    if query is None or not is_private_chat(update) or not isinstance(message, Message):
        return
    await query.answer()
    if message.chat_id != query.from_user.id or not await ui.member(update, context):
        return
    action, _, rest = str(query.data).removeprefix(PREFIX).partition(":")
    raw_id, _, raw_target = rest.partition(":")
    request = _Action(action, ui.number(raw_id), ui.number(raw_target))
    logger.info("selected /gifts action {action}", action=action, gift_id=request.gift_id)
    reply = await _dispatch(context, query.from_user.id, request)
    await ui.deliver(message, reply)
