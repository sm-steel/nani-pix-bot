"""Building and sending the text clues a buyer paid for: the clue message
itself (also reused by the share flow), the DM, and the topic notice."""

import html
from collections.abc import Callable

from loguru import logger
from sqlalchemy.orm import Session
from telegram import InlineKeyboardMarkup, User
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.jobs.moments import CharmMoment, post_charm_moment
from nani_pix_bot.models import CluePurchase
from nani_pix_bot.models.enums import ClueKind, ConsumableKind
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n
from nani_pix_bot.services.clues import reveal, text
from nani_pix_bot.services.game import TitleField


def _letter_lines(
    titles: list[tuple[TitleField, str]],
    pick: Callable[..., str | None],
    lang: str,
    *,
    numbers_matter: bool,
) -> list[str]:
    """One bullet per title that has a letter at all."""
    lines = []
    for field, title in titles:
        letter = pick(title, numbers_matter=numbers_matter)
        if letter is None:
            continue
        field_name = i18n.t(f"title_field.{field.value}", lang)
        lines.append(i18n.t("clue.letter_line", lang, field=field_name, letter=html.escape(letter)))
    return lines


def _shape_entry(field: TitleField, title: str, shape: str, lang: str, numbers_matter: bool) -> str:
    return i18n.t(
        "clue.title_shape_entry",
        lang,
        field=i18n.t(f"title_field.{field.value}", lang),
        shape=html.escape(shape),
        lengths=", ".join(map(str, text.word_lengths(title, numbers_matter=numbers_matter))),
    )


def _shape_entries(
    titles: list[tuple[TitleField, str]],
    owned: set[ClueKind],
    lang: str,
    numbers_matter: bool,
    saved: dict[str, str],
) -> list[str]:
    """One shape block per title, with the letters the buyer owns filled in."""
    entries = []
    for field, title in titles:
        shape = text.title_shape(
            title,
            reveal_first=ClueKind.FIRST_LETTER in owned,
            reveal_last=ClueKind.LAST_LETTER in owned,
            numbers_matter=numbers_matter,
            letter=reveal.letter_for(saved, field),
        )
        entries.append(_shape_entry(field, title, shape, lang, numbers_matter))
    return entries


def _random_entries(
    titles: list[tuple[TitleField, str]], saved: dict[str, str], lang: str, *, numbers_matter: bool
) -> list[str]:
    lines = []
    for field, title in titles:
        offsets = text.occurrences(
            title, reveal.letter_for(saved, field), numbers_matter=numbers_matter
        )
        if offsets:
            lines.append(
                i18n.t(
                    "clue.random_letter_entry",
                    lang,
                    field=i18n.t(f"title_field.{field.value}", lang),
                    letter=html.escape(title[offsets[0]]),
                    positions=", ".join(str(offset + 1) for offset in offsets),
                )
            )
    return lines


def _text_clue_message(
    game: Game,
    kind: ClueKind,
    owned: set[ClueKind],
    lang: str,
    saved: dict[str, str],
) -> str:
    """Render a text clue as HTML, including bought letters in a title shape."""
    header = i18n.t(f"clue.{kind.value}", lang)
    if kind in reveal.METADATA_KINDS:
        value = reveal.metadata_value(game, kind)
        return f"{header}\n<b>{html.escape(value)}</b>" if value else i18n.t("shop.stale", lang)
    titles = game_service.clue_titles(game, saved.get("lang", lang))
    if not titles:
        logger.error("no title for a {kind} clue", kind=kind.value, game_id=game.id)
        return i18n.t("shop.stale", lang)
    numbers_matter = bool(game.numbers_matter)
    if kind in {ClueKind.BLUEPRINT, ClueKind.TITLE_SHAPE}:
        letters = (
            {ClueKind.FIRST_LETTER, ClueKind.LAST_LETTER} if kind is ClueKind.BLUEPRINT else owned
        )
        body = _shape_entries(titles, letters, lang, numbers_matter=numbers_matter, saved=saved)
    elif kind is ClueKind.RANDOM_LETTER:
        body = _random_entries(titles, saved, lang, numbers_matter=numbers_matter)
    else:
        pick = text.first_char if kind is ClueKind.FIRST_LETTER else text.last_char
        body = _letter_lines(titles, pick, lang, numbers_matter=numbers_matter)
    return "\n".join([header, *body]) if body else i18n.t("shop.stale", lang)


def _letter_shape(
    session: Session, game: Game, lang: str, saved: dict[str, str], private: list[CluePurchase]
) -> str:
    for row in private:
        if row.kind in {ClueKind.BLUEPRINT, ClueKind.TITLE_SHAPE}:
            data = {**saved, **(row.reveal or {})}
            owned = {ClueKind(p.kind) for p in private}
            return _text_clue_message(game, ClueKind(row.kind), owned, lang, data)
    title_lang = saved.get("lang", lang)
    public = reveal.public_shapes(session, game, title_lang)
    numbers_matter = bool(game.numbers_matter)
    entries = []
    for field, title in game_service.clue_titles(game, title_lang):
        if field in public:
            shown = public[field]
            shown.update(
                text.occurrences(
                    title, reveal.letter_for(saved, field), numbers_matter=numbers_matter
                )
            )
            shape = text.shape_at(title, shown, numbers_matter=numbers_matter)
            entries.append(_shape_entry(field, title, shape, lang, numbers_matter))
    return "\n".join(entries)


def paid_text_message(
    session: Session, game: Game, row: CluePurchase, lang: str, shared: bool = False
) -> str:
    """Render a stored text purchase for its buyer or for the group."""
    kind = ClueKind(row.kind)
    bought = reveal.purchases(session, game.id, row.player_id)
    owned = {ClueKind(p.kind) for p in bought}
    saved = row.reveal or {}
    if kind is ClueKind.RANDOM_LETTER and saved:
        message = _text_clue_message(game, kind, owned, lang, saved)
        include_owned = not shared or ClueKind.BLUEPRINT in owned
        shape = _letter_shape(session, game, lang, saved, bought if include_owned else [])
        return f"{message}\n\n{shape}" if shape else message
    if not shared and kind in {ClueKind.BLUEPRINT, ClueKind.TITLE_SHAPE}:
        random_purchase = next((p for p in bought if p.kind == ClueKind.RANDOM_LETTER), None)
        if random_purchase is not None and random_purchase.reveal:
            saved = {**random_purchase.reveal, **saved}
    return _text_clue_message(game, kind, owned, lang, saved)


async def deliver_text_clue(
    context: ContextTypes.DEFAULT_TYPE,
    user: User,
    message: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """DM the clue; False (logged) if Telegram refused it, so the caller
    can refund."""
    try:
        await context.bot.send_message(
            chat_id=user.id, text=message, parse_mode="HTML", reply_markup=reply_markup
        )
    except TelegramError:
        logger.exception("could not DM a text clue")
        return False
    return True


async def deliver_image_clue(
    context: ContextTypes.DEFAULT_TYPE,
    user: User,
    photo: bytes,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
) -> str | None:
    """DM the clue picture; its Telegram file_id (for the share flow), or
    None (logged) if Telegram refused it, so the caller can refund."""
    try:
        message = await context.bot.send_photo(
            chat_id=user.id, photo=photo, caption=caption, reply_markup=reply_markup
        )
    except TelegramError:
        logger.exception("could not DM an image clue")
        return None
    return message.photo[-1].file_id


def bought_notice(buyer_name: str, kind: ClueKind, lang: str) -> str:
    """The topic line saying someone bought a clue (not what it says)."""
    return i18n.t(
        "shop.bought_notice",
        lang,
        name=buyer_name,
        item=i18n.t(f"shop.item_name.{kind.value}", lang),
    )


def token_moment(user: User, handle: str, pill: str, notice: str, lang: str) -> CharmMoment:
    """The card for a clue paid with a token: the notice is its caption."""
    return CharmMoment(
        kind=ConsumableKind.CLUE_TICKET,
        user_id=user.id,
        display_name=pill,
        title=i18n.t("shop.token_card_title", lang),
        detail=i18n.t("shop.token_card_detail", lang, name=handle),
        caption=notice,
    )


async def post_bought_notice(
    context: ContextTypes.DEFAULT_TYPE,
    game_id: int,
    notice: str,
    kind: ClueKind,
    moment: CharmMoment | None = None,
) -> None:
    """Tell the game topic that someone bought a clue: a moment card when it was
    paid with a token, else `notice` as plain text."""
    if moment is not None:
        await post_charm_moment(context, moment, game_id=game_id)
        return
    try:
        await context.bot.send_message(
            chat_id=context.bot_data["group_chat_id"],
            message_thread_id=context.bot_data["game_topic_id"],
            text=notice,
        )
    except TelegramError:
        logger.opt(exception=True).warning(
            "could not post the {kind} clue-bought notice", kind=kind.value, game_id=game_id
        )
        return
    logger.info(
        "posted the {kind} clue-bought notice to the group", kind=kind.value, game_id=game_id
    )


async def share_clue(context: ContextTypes.DEFAULT_TYPE, text: str, file_id: str | None) -> bool:
    """Post a bought clue to the game topic: the photo (by its stored
    file_id) with `text` as caption, or `text` alone as an HTML message.
    False (logged) if Telegram refused it, so the caller can undo the mark."""
    target = {
        "chat_id": context.bot_data["group_chat_id"],
        "message_thread_id": context.bot_data["game_topic_id"],
    }
    try:
        if file_id is None:
            await context.bot.send_message(text=text, parse_mode="HTML", **target)
        else:
            await context.bot.send_photo(photo=file_id, caption=text, parse_mode="HTML", **target)
    except TelegramError:
        logger.exception("could not share a clue to the game topic")
        return False
    return True
