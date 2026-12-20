"""Marathon and album command entry points and the private archive."""

import asyncio
import re
from dataclasses import dataclass, replace

from loguru import logger
from sqlalchemy.orm import Session
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands import newyear_archive_views as views
from nani_pix_bot.commands.achievements.common import dm_link, outsider_refusal, resolve_owner
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import settings
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.seasons import story_room, story_store

PREFIX = "ny:"
VISITOR_PAYLOAD = re.compile(r"ny_album_([a-zA-Z0-9_]{1,32})")


@dataclass(frozen=True)
class Destination:
    """A requested archive page, with the latest season as the default."""

    kind: str
    season: int = 0
    focus: int = 0
    owner: int | str | None = None


def _title(season: SeasonSchedule, lang: str) -> str:
    run = registry.get(season.run_id)
    return run.name(lang) if run is not None else t("marathon.menu", lang)


def _language(context: ContextTypes.DEFAULT_TYPE) -> str:
    with session_scope(context.bot_data["session_factory"]) as session:
        return settings.get_language(session)


async def _reply(message: Message, view: views.View) -> None:
    keyboard = InlineKeyboardMarkup(view.rows) if view.rows else None
    if view.photo is None:
        await message.reply_text(view.text, reply_markup=keyboard)
    else:
        await message.reply_photo(photo=view.photo, caption=view.text, reply_markup=keyboard)


def _select_season(page: views.Page, seasons: tuple[SeasonSchedule, ...], lang: str) -> views.View:
    kind = "album" if page.kind == "albums" else "marathon"
    rows = tuple(
        (
            replace(page, season=season.id).button(
                f"{_title(season, lang)} · {season.start_at:%Y-%m-%d}", kind
            ),
        )
        for season in seasons
    )
    return views.View(t("newyear.archive", lang), rows)


def _render(session: Session, page: views.Page, viewer: int, lang: str) -> views.View | None:
    seasons = story_store.archives(session)
    if page.kind in ("seasons", "albums"):
        return _select_season(page, seasons, lang)
    season = next((row for row in seasons if row.id == page.season), None)
    if season is None:
        return None
    if page.kind in ("marathon", "episode"):
        progress = story_store.read_progress(session, season.id)
        if page.kind == "episode":
            return views.replay_view(page, progress, lang)
        return views.marathon_view(page, progress, _title(season, lang), lang)
    return views.album_view(
        page, story_store.owned_cards(session, season.id, page.owner), viewer, lang
    )


def _read_view(
    context: ContextTypes.DEFAULT_TYPE, page: views.Page, viewer: int, lang: str
) -> views.View | None:
    with session_scope(context.bot_data["session_factory"]) as session:
        return _render(session, page, viewer, lang)


async def open_archive(
    message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    viewer: int,
    destination: Destination,
) -> None:
    """Check membership and resolve the selected archive destination."""
    refusal = await outsider_refusal(context, viewer, destination.kind)
    if refusal is not None:
        await message.reply_text(refusal)
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        seasons = story_store.archives(session)
        target = destination.owner
        owner = (
            target
            if isinstance(target, int)
            else resolve_owner(session, viewer, [target] if target else [])
        )
    if not seasons or owner is None:
        key = "newyear.archive_empty" if not seasons else "newyear.unavailable"
        logger.info("archive page unavailable for {page}", page=destination.kind)
        await message.reply_text(t(key, lang))
        return
    page = views.Page(
        destination.kind, destination.season or seasons[0].id, owner, destination.focus
    )
    view = await asyncio.to_thread(_read_view, context, page, viewer, lang)
    await _reply(message, view if view is not None else views.View(t("newyear.unavailable", lang)))
    logger.info("opened archived {page}", page=destination.kind, season_id=page.season)


async def _command(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str) -> None:
    message, user = update.effective_message, update.effective_user
    if message is None or user is None:
        return
    owner_arg = context.args[0] if kind == "album" and context.args else None
    if is_private_chat(update):
        await open_archive(message, context, user.id, Destination(kind, owner=owner_arg))
        return
    if is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    ):
        lang = _language(context)
        payload = f"ny_{kind}"
        if owner_arg:
            visitor_payload = f"ny_album_{owner_arg.lstrip('@')}"
            if VISITOR_PAYLOAD.fullmatch(visitor_payload):
                payload = visitor_payload
        url = dm_link(context, payload)
        markup = (
            InlineKeyboardMarkup([[InlineKeyboardButton(t("newyear.private", lang), url=url)]])
            if url
            else None
        )
        await message.reply_text(t("newyear.dm_only", lang), reply_markup=markup)
        logger.info("offered a private link to {page}", page=kind)


async def marathon_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open Marathon progress or link to its private view."""
    await _command(update, context, "marathon")


async def album_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the current or most recent ending card album."""
    await _command(update, context, "album")


def _display(context: ContextTypes.DEFAULT_TYPE, page: views.Page, viewer: int) -> bool:
    with session_scope(context.bot_data["session_factory"]) as session:
        return any(row.id == page.season for row in story_store.archives(session)) and (
            story_room.display_card(session, page.season, page.owner, viewer, page.focus)
        )


async def archive_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Revalidate the schedule, membership and ownership on every archive action."""
    query = update.callback_query
    if query is None:
        return
    lang = _language(context)
    page = views.parse_page(query.data or "")
    if not is_private_chat(update) or not isinstance(query.message, Message) or page is None:
        logger.warning("refused stale or non-private archive action")
        await query.answer(t("newyear.unavailable", lang), show_alert=True)
        return
    viewer = query.from_user.id
    refusal = await outsider_refusal(context, viewer, "archive")
    if refusal is not None:
        await query.answer(refusal, show_alert=True)
        return
    if page.kind == "display":
        saved = await asyncio.to_thread(_display, context, page, viewer)
        key = "album.displayed" if saved else "album.room_unavailable"
        logger.info("album room action saved={saved}", saved=saved, season_id=page.season)
        await query.answer(t(key, lang), show_alert=True)
        return
    view = await asyncio.to_thread(_read_view, context, page, viewer, lang)
    if view is None:
        logger.warning(
            "refused unavailable archive page {page}", page=page.kind, season_id=page.season
        )
        await query.answer(t("newyear.unavailable", lang), show_alert=True)
        return
    await query.answer()
    await _reply(query.message, view)
    logger.info("opened archive page {page}", page=page.kind, season_id=page.season)
