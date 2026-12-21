"""Inline-button router for the DM clue shop (`shop:` callbacks). Text and
image clues are bought here, and a bought clue can be shared to the group."""

from dataclasses import dataclass, replace

from loguru import logger
from sqlalchemy.orm import Session
from telegram import CallbackQuery, Update, User
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from nani_pix_bot.commands.shop import images, ofuda_button, parsing, selection, share, tile_grid
from nani_pix_bot.commands.shop.deliver import (
    bought_notice,
    deliver_image_clue,
    deliver_text_clue,
    paid_text_message,
    post_bought_notice,
    token_moment,
)
from nani_pix_bot.commands.shop.keyboards import (
    SHOP_BACK_PREFIX,
    SHOP_BUY_PREFIX,
    SHOP_OFUDA_PREFIX,
    SHOP_PAY_PREFIX,
    SHOP_SHARE_PREFIX,
    SHOP_TILE_PREFIX,
    share_keyboard,
)
from nani_pix_bot.db import session_scope
from nani_pix_bot.models import CluePurchase
from nani_pix_bot.models.enums import ClueKind
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.clues import shop
from nani_pix_bot.services.clues.shop import (
    TEXT_KINDS,
    PurchaseRequest,
    Refusal,
    ShopRefusedError,
)
from nani_pix_bot.services.cosmetics import flair


@dataclass(frozen=True)
class _Bought:
    """What a committed text-clue purchase needs for its Telegram sends."""

    lang: str
    purchase_id: int
    amount: int
    message: str
    buyer: str
    token_used: bool = False  # paid with a clue token, not 💠


@dataclass(frozen=True)
class _ImageBought:
    """What a committed image-clue purchase needs for its Telegram sends."""

    lang: str
    purchase_id: int
    amount: int
    photo: bytes
    caption_key: str
    buyer: str
    token_used: bool = False  # paid with a clue token, not 💠


async def _route_selection(
    context: ContextTypes.DEFAULT_TYPE, query: CallbackQuery, user: User
) -> bool:
    data = query.data or ""
    parsed = parsing.parse_selection(data)
    if parsed is None:
        return False
    tap = selection.BuyTap(
        query,
        user,
        parsed.game_id,
        parsed.kind,
        tile_index=parsed.index if parsed.kind is ClueKind.TILE else None,
        screenshot_count=parsed.index if parsed.kind is ClueKind.SCREENSHOT else None,
        expected_price=parsed.price,
        use_ticket=parsed.use_ticket,
    )
    if not await selection.member_ok(context, query, user):
        return True
    if tap.expected_price is None and not tap.use_ticket:
        await selection.alert_refusal(context, tap, ShopRefusedError(Refusal.PRICE_CHANGED))
        return True
    if not data.startswith(SHOP_PAY_PREFIX):
        prepared = await selection.prepare(context, tap, choose_payment=parsed.choose_payment)
        if prepared is None:
            return True
        tap = prepared
    if tap.kind in TEXT_KINDS:
        await _buy_text(context, tap)
    elif tap.kind is ClueKind.SCREENSHOT:
        await _buy_screenshot(context, tap)
    elif tap.kind is ClueKind.TILE:
        await _buy_tile(context, tap, clear_grid=data.startswith(SHOP_TILE_PREFIX))
    else:
        await selection.alert_refusal(context, tap, ShopRefusedError(Refusal.UNAVAILABLE))
    return True


async def shop_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route clue shop actions and acknowledge malformed callbacks."""
    query = update.callback_query
    if query is None or query.data is None or query.from_user is None:
        return
    if query.data.startswith((SHOP_BUY_PREFIX, SHOP_TILE_PREFIX, SHOP_PAY_PREFIX)):
        handled = await _route_selection(context, query, query.from_user)
    elif query.data.startswith(SHOP_BACK_PREFIX):
        handled = await selection.route_back(context, query, query.from_user)
    elif query.data.startswith(SHOP_SHARE_PREFIX):
        handled = await share.route_share(context, query, query.from_user)
    elif query.data.startswith(SHOP_OFUDA_PREFIX):
        handled = await ofuda_button.route_ofuda(context, query, query.from_user)
    else:
        handled = False
    if not handled:
        logger.warning("ignoring shop callback {data!r}", data=query.data)
        await query.answer()


async def _buy_text(context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap) -> None:
    try:
        bought = _purchase(context.bot_data["session_factory"], tap)
    except ShopRefusedError as refused:
        await selection.alert_refusal(context, tap, refused)
        return
    await _deliver(context, tap, bought)


def _charge(
    session: Session, tap: selection.BuyTap, request: PurchaseRequest
) -> tuple[Game, CluePurchase, int]:
    """Charge and record `request` for the tapping player inside the
    caller's transaction; a refusal raises ShopRefusedError."""
    selection.require_fresh(session, tap)
    buyer = players.get_or_create_player(session, tap.user.id, username=tap.user.username)
    game = shop.active_game_for(session, tap.game_id)
    if game is None:
        logger.warning(
            "tapped a {kind} clue button, but the round is over",
            kind=tap.kind.value,
            game_id=tap.game_id,
        )
        raise ShopRefusedError(Refusal.NO_GAME)
    bought = shop.purchase(session, game, buyer, request)
    amount = 0 if bought.token_used else request.expected_price or 0
    return game, bought, amount


def _purchase(session_factory, tap: selection.BuyTap) -> _Bought:
    """One transaction: charge, record, and build the messages. A refusal
    raises ShopRefusedError out of the block, rolling everything back."""
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        game, row, amount = _charge(session, tap, tap.request(lang))
        return _Bought(
            lang=lang,
            purchase_id=row.id,
            amount=amount,
            message=paid_text_message(session, game, row, lang),
            buyer=_buyer_label(session, tap),
            token_used=row.token_used,
        )


def _buyer_label(session: Session, tap: selection.BuyTap) -> str:
    """The buyer's name for the topic notice, with their flair (read in the
    purchase's own transaction)."""
    return flair.named(session, tap.user.id, tap.user.full_name)


async def _fail_delivery(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, bought: _Bought | _ImageBought
) -> None:
    """Refund a purchase whose clue Telegram would not take, and say so."""
    _refund(context.bot_data["session_factory"], bought.purchase_id)
    key = "shop.delivery_failed_token" if bought.token_used else "shop.delivery_failed"
    await tap.query.answer(i18n.t(key, bought.lang, amount=bought.amount), show_alert=True)


async def _announce(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, bought: _Bought | _ImageBought
) -> None:
    """Post the topic notice, then answer the tap — in that order, so a
    callback that timed out (BadRequest on the answer) skips nothing."""
    notice = bought_notice(bought.buyer, tap.kind, bought.lang)
    moment = None
    if bought.token_used:
        with session_scope(context.bot_data["session_factory"]) as session:
            lang = bought.lang
            handle = players.image_name(session, tap.user.id, lang)
            pill = players.image_name(session, tap.user.id, lang, tap.user.full_name)
        moment = token_moment(tap.user, handle, pill, notice, bought.lang)
    await post_bought_notice(context, tap.game_id, notice, tap.kind, moment)
    try:
        await tap.query.answer()
    except BadRequest:
        logger.opt(exception=True).warning("could not answer the shop callback")


async def _deliver(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, bought: _Bought
) -> None:
    """After the commit, DM the clue and either refund or post the group notice."""
    markup = share_keyboard(bought.purchase_id, bought.lang)
    if not await deliver_text_clue(context, tap.user, bought.message, markup):
        await _fail_delivery(context, tap, bought)
        return
    _log_delivered(tap, bought.purchase_id)
    await _announce(context, tap, bought)


def _log_delivered(tap: selection.BuyTap, purchase_id: int) -> None:
    logger.info(
        "DM'd the {kind} clue (purchase {purchase_id})",
        kind=tap.kind.value,
        purchase_id=purchase_id,
        game_id=tap.game_id,
    )


def _refund(session_factory, purchase_id: int) -> None:
    with session_scope(session_factory) as session:
        row = session.get(CluePurchase, purchase_id)
        if row is None:
            logger.error(
                "cannot refund purchase {purchase_id}: row is gone", purchase_id=purchase_id
            )
            return
        game_id = row.game_id
        shop.refund(session, row)
    logger.error(
        "clue delivery failed; refunded purchase {purchase_id}",
        purchase_id=purchase_id,
        game_id=game_id,
    )


async def _find_screenshot(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, plan: images.ScreenshotPlan
) -> images.FetchedScreenshot | None:
    """The screenshot to sell, or None after alerting why there is none:
    nothing unused left, or the fetch itself failed (nobody was charged)."""
    try:
        fetched = await images.fetch_extra_screenshot(context, plan)
    except images.ScreenshotFetchError:
        await tap.query.answer(i18n.t("shop.screenshot_fetch_failed", plan.lang), show_alert=True)
        return None
    if fetched is None:
        await tap.query.answer(i18n.t("shop.no_screenshot_left", plan.lang), show_alert=True)
    return fetched


async def _buy_screenshot(context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap) -> None:
    """Network first, charge second: nobody pays for a screenshot that
    could not be found, downloaded or pixelated."""
    session_factory = context.bot_data["session_factory"]
    try:
        with session_scope(session_factory) as session:
            selection.require_fresh(session, tap)
            plan = images.screenshot_plan(
                session,
                tap.user,
                tap.game_id,
                payment=tap.request(settings.get_language(session)),
            )
        fetched = await _find_screenshot(context, tap, plan)
        if fetched is None:
            return
        with session_scope(session_factory) as session:
            request = replace(
                tap.request(plan.lang),
                screenshot_url=fetched.url,
                screenshot_fingerprint=fetched.fingerprint,
                screenshot_original=fetched.original,
                screenshot_from_author=fetched.from_author,
            )
            _, row, amount = _charge(session, tap, request)
            bought = _ImageBought(
                plan.lang,
                row.id,
                amount,
                fetched.pixelated,
                "clue.screenshot_caption",
                _buyer_label(session, tap),
                row.token_used,
            )
    except ShopRefusedError as refused:
        await selection.alert_refusal(context, tap, refused)
        return
    if await _send_image(context, tap, bought):
        await _announce(context, tap, bought)


async def _buy_tile(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, *, clear_grid: bool
) -> None:
    """A tap on a grid cell; a forged or stale one is refused by the shop."""
    bought = await _buy_and_send_tile(context, tap)
    if bought is None:
        return
    if clear_grid:
        await tile_grid.clear_grid(tap.query)
    await _announce(context, tap, bought)


async def _buy_and_send_tile(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap
) -> _ImageBought | None:
    """Charge and DM the tile; None if refused, or if the DM failed (refunded)."""
    try:
        bought = _purchase_tile(context.bot_data["session_factory"], tap)
    except ShopRefusedError as refused:
        await selection.alert_refusal(context, tap, refused)
        return None
    return bought if await _send_image(context, tap, bought) else None


def _purchase_tile(session_factory, tap: selection.BuyTap) -> _ImageBought:
    """One transaction: charge, record, and render the reveal (it needs
    the deferred original image). A refusal rolls everything back."""
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        game, row, amount = _charge(session, tap, tap.request(lang))
        if row.tile_index is None:
            raise RuntimeError("a bought tile has no tile_index")
        photo = images.render_tile_clue(session, game, row.tile_index)
        return _ImageBought(
            lang,
            row.id,
            amount,
            photo,
            "clue.tile_caption",
            _buyer_label(session, tap),
            row.token_used,
        )


async def _send_image(
    context: ContextTypes.DEFAULT_TYPE, tap: selection.BuyTap, bought: _ImageBought
) -> bool:
    """DM the picture; on failure refund and alert (False), on success
    remember its file_id for the share flow."""
    file_id = await deliver_image_clue(
        context,
        tap.user,
        bought.photo,
        i18n.t(bought.caption_key, bought.lang),
        share_keyboard(bought.purchase_id, bought.lang),
    )
    if file_id is None:
        await _fail_delivery(context, tap, bought)
        return False
    _log_delivered(tap, bought.purchase_id)
    with session_scope(context.bot_data["session_factory"]) as session:
        row = session.get(CluePurchase, bought.purchase_id)
        if row is not None:
            row.telegram_file_id = file_id
    return True
