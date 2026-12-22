"""Refundable clue purchases and proportional HARD MODE cashback deductions."""

from dataclasses import dataclass
from datetime import datetime

from loguru import logger
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, aliased

from nani_pix_bot.models.clue_purchase import CluePurchase
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import ClueKind, CurrencyReason
from nani_pix_bot.models.player import Player
from nani_pix_bot.services import players
from nani_pix_bot.services.clues import token_clues
from nani_pix_bot.services.economy import earning, wallet


@dataclass(frozen=True)
class RefundableItem:
    """One un-refunded clue purchase, as the admin /refund picker lists it."""

    purchase_id: int
    game_id: int
    kind: ClueKind
    amount: int  # what the refund pays: the charge minus cashback_deducted
    created_at: datetime
    cashback_deducted: int = 0


def _refundable(stmt: Select) -> Select:
    """`stmt` narrowed to refundable purchases: paid in 💠 (a token purchase
    charged nothing to give back) and still held. A refunded purchase's row is
    deleted (refund()), so whatever is left is refundable."""
    return stmt.join(CurrencyTransfer, CurrencyTransfer.id == CluePurchase.transfer_id).where(
        CluePurchase.token_used.is_(False)
    )


def refundable_player_ids(session: Session) -> list[int]:
    """Everyone with at least one refundable purchase, in no particular order."""
    stmt = _refundable(select(CluePurchase.player_id).distinct())
    return list(session.scalars(stmt))


def refundable_purchases(session: Session, player_id: int) -> list[RefundableItem]:
    """Every refundable clue purchase `player_id` holds, newest first."""
    stmt = (
        _refundable(select(CluePurchase, CurrencyTransfer.amount))
        .where(CluePurchase.player_id == player_id)
        .order_by(CluePurchase.created_at.desc(), CluePurchase.id.desc())
    )
    items = []
    for row, charged in session.execute(stmt):
        share = cashback_share(session, row.game_id, player_id, charged)
        items.append(
            RefundableItem(
                row.id, row.game_id, ClueKind(row.kind), charged - share, row.created_at, share
            )
        )
    return items


def _cashback_already_deducted(session: Session, game_id: int, player_id: int) -> int:
    """How much of the game's cashback earlier refunds already kept back:
    each REFUND row paid its charge minus that deduction."""
    charge = aliased(CurrencyTransfer)
    stmt = (
        select(func.coalesce(func.sum(charge.amount - CurrencyTransfer.amount), 0))
        .select_from(CurrencyTransfer)
        .join(charge, charge.id == CurrencyTransfer.reverses_id)
        .where(
            CurrencyTransfer.reason == CurrencyReason.REFUND,
            CurrencyTransfer.game_id == game_id,
            CurrencyTransfer.to_player_id == player_id,
        )
    )
    return int(session.scalar(stmt) or 0)


def cashback_share(session: Session, game_id: int, player_id: int, charged: int) -> int:
    """The part of a still-held `charged` clue charge that the game's
    HARD MODE cashback already paid back, so a refund keeps it back: the
    cashback not yet deducted, pro rata over the player's remaining clue
    spend (this charge included). Refunding every purchase deducts the
    cashback exactly once. 0 for a game that paid no cashback."""
    cashback = wallet.game_total(
        session, player_id=player_id, game_id=game_id, reason=CurrencyReason.CASHBACK
    )
    if not cashback:
        return 0
    remaining = cashback - _cashback_already_deducted(session, game_id, player_id)
    spent = earning.clue_spend(session, game_id).get(player_id, 0)
    if remaining <= 0 or spent <= 0:
        return 0
    return min(charged, remaining * charged // spent)


def refund(session: Session, purchase_row: CluePurchase) -> int:
    """Undo a purchase — a clue that could not be delivered, or an admin
    /refund: pay the charge back (house -> player, naming it via
    reverses_id) less any cashback already paid on it (cashback_share), and
    drop the row. Returns the refunded amount."""
    if purchase_row.transfer_id is None:  # paid with a clue token (token_used)
        return token_clues.refund(session, purchase_row)
    return _refund_currency(session, purchase_row, purchase_row.transfer_id)


def _refund_currency(session: Session, purchase_row: CluePurchase, transfer_id: int) -> int:
    charge = session.get(CurrencyTransfer, transfer_id)
    buyer = session.get(Player, purchase_row.player_id)
    if charge is None or buyer is None:
        msg = f"refund of purchase {purchase_row.id}: missing charge or buyer"
        raise ValueError(msg)
    share = cashback_share(session, purchase_row.game_id, buyer.telegram_user_id, charge.amount)
    amount = charge.amount - share
    if amount > 0:
        wallet.credit(
            session,
            buyer,
            amount,
            wallet.LedgerEntry(
                CurrencyReason.REFUND, game_id=purchase_row.game_id, reverses_id=charge.id
            ),
        )
    session.delete(purchase_row)
    logger.info(
        "refunded {kind} clue purchase {purchase_id} ({amount} 💠 to {recipient},"
        " {cashback_deducted} 💠 cashback kept back)",
        kind=ClueKind(purchase_row.kind).value,
        purchase_id=purchase_row.id,
        amount=amount,
        cashback_deducted=share,
        recipient=players.describe_player_id(session, buyer.telegram_user_id),
        recipient_id=buyer.telegram_user_id,
        game_id=purchase_row.game_id,
        screenshot_url=purchase_row.screenshot_url,
    )
    token_clues.emit_refunded(session, purchase_row)
    return amount


def refund_game(session: Session, game_id: int) -> int:
    """Refund every clue purchase of a game that is being deleted (its
    purchase rows would otherwise vanish with it, unrefunded). Returns
    how many were refunded."""
    rows = list(session.scalars(select(CluePurchase).where(CluePurchase.game_id == game_id)))
    for row in rows:
        refund(session, row)
    logger.info("refunded {count} clue purchase(s)", count=len(rows), game_id=game_id)
    return len(rows)
