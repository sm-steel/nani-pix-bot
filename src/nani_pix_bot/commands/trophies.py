"""Private trophy cabinet and owner-controlled display."""

from loguru import logger
from sqlalchemy.orm import Session
from telegram import Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands.helpers import ny27_rewards as ui
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import players, settings
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.ny27_cabinet import (
    DisplayChoice,
    Trophy,
    TrophySlot,
    cabinet,
    displayed,
    set_display,
)

PREFIX = "nyt:"
_SLOTS = {
    "0": TrophySlot.PROFILE,
    "1": TrophySlot.ROOM_LEFT,
    "2": TrophySlot.ROOM_RIGHT,
}


def _menu(session: Session, player_id: int, lang: str, page: int) -> ui.Reply:
    trophies = cabinet(session, player_id)
    if not trophies:
        return ui.Reply(t("trophies.empty", lang))
    page = min(page, (len(trophies) - 1) // ui.PAGE_SIZE)
    start = page * ui.PAGE_SIZE
    rows = tuple(
        (ui.button(t(f"trophies.name.{trophy.key}", lang), f"{PREFIX}view:{trophy.key}"),)
        for trophy in trophies[start : start + ui.PAGE_SIZE]
    )
    nav = ui.pager(len(trophies), page, f"{PREFIX}list:")
    return ui.Reply(t("trophies.title", lang), rows + ((nav,) if nav else ()))


def _slot_row(
    session: Session,
    trophy: Trophy,
    index: str,
    slot: TrophySlot,
    lang: str,
) -> tuple[ui.Button, ...]:
    is_displayed = displayed(session, trophy.player_id, slot) == trophy.key
    action = "clear" if is_displayed else "set"
    return (
        ui.button(
            t(f"trophies.{action}.{slot.value}", lang), f"{PREFIX}{action}:{index}:{trophy.key}"
        ),
    )


def _detail(session: Session, player_id: int, key: str, lang: str) -> ui.Reply:
    trophy = next((entry for entry in cabinet(session, player_id) if entry.key == key), None)
    back = (ui.button(t("ny27.back", lang), f"{PREFIX}list:0"),)
    if trophy is None:
        logger.warning("refused unavailable trophy {trophy}", trophy=key)
        return ui.Reply(t("trophies.unavailable", lang), (back,))
    owner = players.display_name(session, trophy.player_id, unmasked=True)
    day = trophy.awarded_at.astimezone(settings.get_group_timezone(session)).date()
    text = t(
        "trophies.detail",
        lang,
        trophy=t(f"trophies.name.{key}", lang),
        owner=owner,
        date=day,
        run=t("ny27.run", lang),
    )
    rows = tuple(_slot_row(session, trophy, index, slot, lang) for index, slot in _SLOTS.items())
    return ui.Reply(text, (*rows, back), f"trophies/{key}.png")


def _action(session: Session, player_id: int, data: str, lang: str) -> ui.Reply:
    action, _, rest = data.removeprefix(PREFIX).partition(":")
    if action == "list":
        return _menu(session, player_id, lang, ui.number(rest))
    if action == "view":
        return _detail(session, player_id, rest, lang)
    raw_slot, _, key = rest.partition(":")
    slot = _SLOTS.get(raw_slot)
    if slot is not None and action == "set":
        set_display(session, player_id, player_id, DisplayChoice(slot, key))
    if slot is not None and action == "clear":
        set_display(session, player_id, player_id, DisplayChoice(slot, None, expected=key))
    return _detail(session, player_id, key, lang)


async def open_menu(message: Message, context: ContextTypes.DEFAULT_TYPE, player_id: int) -> None:
    """Open the player's trophies in an authorized private chat."""
    with session_scope(context.bot_data["session_factory"]) as session:
        reply = _menu(session, player_id, settings.get_language(session), 0)
    logger.info("opened /trophies")
    await ui.deliver(message, reply)


async def trophies_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Enter the trophy cabinet or offer its private-chat link."""
    message = update.effective_message
    if isinstance(message, Message) and await ui.open_privately(update, context, "trophies"):
        await open_menu(message, context, message.chat_id)


async def trophies_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle a trophy tap in the owner's private chat."""
    query = update.callback_query
    message = update.effective_message
    if query is None or not is_private_chat(update) or not isinstance(message, Message):
        return
    await query.answer()
    if message.chat_id != query.from_user.id or not await ui.member(update, context):
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        reply = _action(session, query.from_user.id, str(query.data), lang)
    logger.info("selected a /trophies action")
    await ui.deliver(message, reply)
