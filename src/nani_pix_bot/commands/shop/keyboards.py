"""Inline keyboards for the DM clue shop."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from nani_pix_bot.models.enums import ClueKind
from nani_pix_bot.services import i18n
from nani_pix_bot.services.clues.shop import Offer
from nani_pix_bot.services.clues.tiles import TILE_GRID

SHOP_PREFIX = "shop:"
SHOP_BUY_PREFIX = f"{SHOP_PREFIX}buy:"
SHOP_TILE_PREFIX = f"{SHOP_PREFIX}tile:"
SHOP_PAY_PREFIX = f"{SHOP_PREFIX}pay:"
SHOP_BACK_PREFIX = f"{SHOP_PREFIX}back:"
SHOP_SHARE_PREFIX = f"{SHOP_PREFIX}share:"
SHOP_OFUDA_PREFIX = f"{SHOP_PREFIX}ofuda:"


def _offer_label(offer: Offer, lang: str) -> str:
    label = i18n.t(f"shop.item.{offer.kind.value}", lang, price=offer.price)
    return label if offer.affordable else i18n.t("shop.locked", lang, label=label)


def shop_keyboard(
    offers: list[Offer], game_id: int, lang: str, ofuda_held: int = 0
) -> InlineKeyboardMarkup:
    """Build the shop menu, quoting each offer's pixel price."""
    rows = [
        [InlineKeyboardButton(_offer_label(o, lang), callback_data=_buy_data(game_id, o))]
        for o in offers
    ]
    if ofuda_held > 0:
        label = i18n.t("shop.ofuda_button", lang, count=ofuda_held)
        rows.append([InlineKeyboardButton(label, callback_data=f"{SHOP_OFUDA_PREFIX}{game_id}")])
    return InlineKeyboardMarkup(rows)


def _buy_data(game_id: int, offer: Offer) -> str:
    action = "q" if offer.token else "p"
    data = f"{SHOP_BUY_PREFIX}{game_id}:{offer.kind.value}:{action}{offer.price}"
    if offer.kind is ClueKind.SCREENSHOT:
        # The owned count lets the callback refuse a stale second tap.
        data += f":{offer.owned_screenshots}"
    return data


def tile_keyboard(game_id: int, price: int, *, choose_payment: bool) -> InlineKeyboardMarkup:
    """Build the grid with the price shown on the shop menu."""
    action = "q" if choose_payment else "p"

    def _cell(index: int) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            str(index + 1), callback_data=f"{SHOP_TILE_PREFIX}{game_id}:r{index}:{action}{price}"
        )

    columns, rows = TILE_GRID
    return InlineKeyboardMarkup(
        [[_cell(row * columns + col) for col in range(columns)] for row in range(rows)]
    )


def payment_keyboard(
    game_id: int, offer: Offer, tickets: int, lang: str, tile_index: int | None
) -> InlineKeyboardMarkup:
    """Build explicit pixel and ticket actions for the selected clue."""
    data = f"{SHOP_PAY_PREFIX}{game_id}:{offer.kind.value}"
    if offer.kind is ClueKind.SCREENSHOT:
        suffix = f":{offer.owned_screenshots}"
    else:
        suffix = "" if tile_index is None else f":r{tile_index}"
    rows = [
        [
            InlineKeyboardButton(
                i18n.t("shop.pay_pixels", lang, price=offer.price),
                callback_data=f"{data}:p{offer.price}{suffix}",
            )
        ]
    ]
    if tickets:
        rows.append(
            [
                InlineKeyboardButton(
                    i18n.t("shop.pay_ticket", lang, count=tickets),
                    callback_data=f"{data}:t{suffix}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                i18n.t("shop.payment_back", lang),
                callback_data=f"{SHOP_BACK_PREFIX}{game_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def share_keyboard(purchase_id: int, lang: str) -> InlineKeyboardMarkup:
    """Build the share action for a delivered clue."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    i18n.t("shop.share_button", lang),
                    callback_data=f"{SHOP_SHARE_PREFIX}{purchase_id}",
                )
            ]
        ]
    )
