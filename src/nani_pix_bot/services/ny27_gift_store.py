"""Transactional mystery envelopes backed by the shared season tables."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from functools import partial
from typing import Any

from loguru import logger
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import CurrencyReason, ItemSource, SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameParticipant, SeasonGift
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.events import as_utc
from nani_pix_bot.services.ny27_gifts import (
    EXHAUSTED_COIN_AWARD,
    GIFT_REWARDS,
    GIFT_THRESHOLDS,
    RUN_ID,
    GiftPrize,
    gift_milestones,
    pick_prize,
)
from nani_pix_bot.services.seasons import gift_envelopes, progress, schedule

_SOURCE = "ny27_mystery"
_COINS = "coins"
_ORNAMENT = "ornament"


class GiftRefusal(StrEnum):
    """Player-visible reasons a mystery gift action cannot proceed."""

    UNAVAILABLE = "unavailable"
    RECIPIENT = "recipient"


@dataclass(frozen=True)
class GiftSent:
    """The persisted recipient and whether this call assigned them."""

    recipient_id: int
    changed: bool


@dataclass(frozen=True)
class GiftTarget:
    """Recipient id with its current Telegram membership result."""

    player_id: int
    member: bool


@dataclass(frozen=True)
class GiftOpened:
    """A permanent mystery gift result with its original sender."""

    sender_id: int
    prize: GiftPrize


def earn(session: Session, season_id: int, player_id: int) -> None:
    """Bring a participant up to their earned envelope thresholds."""
    games = session.scalars(
        select(SeasonGameParticipant.game_id)
        .where(
            SeasonGameParticipant.season_id == season_id,
            SeasonGameParticipant.player_id == player_id,
        )
        .with_for_update()
    ).all()
    keys = [f"{player_id}:{threshold}" for threshold in gift_milestones(len(games))]
    previous = set(
        session.scalars(
            select(SeasonGift.source_key)
            .where(
                SeasonGift.season_id == season_id,
                SeasonGift.source == _SOURCE,
                SeasonGift.source_key.in_(keys),
            )
            .with_for_update()
        )
    )
    for key in keys:
        if key in previous:
            continue
        gift_envelopes.issue(session, gift_envelopes.GiftSource(season_id, player_id, _SOURCE, key))
        logger.info(
            "earned a mystery gift at {milestone}",
            milestone=key,
            recipient_id=player_id,
            season_id=season_id,
        )


def envelopes(session: Session, player_id: int) -> list[SeasonGift]:
    """Return the player's owned envelopes, received gifts and outgoing history."""
    return list(
        session.scalars(
            select(SeasonGift)
            .where(
                SeasonGift.source == _SOURCE,
                or_(SeasonGift.recipient_id == player_id, SeasonGift.sender_id == player_id),
            )
            .order_by(SeasonGift.id.desc())
        )
    )


def next_milestone(session: Session, player_id: int) -> tuple[int, int] | None:
    """Completed games and the next free envelope threshold during the New Year run."""
    season = schedule.active(session)
    if season is None or season.run_id != RUN_ID:
        return None
    participants = SeasonGameParticipant
    count = (
        select(func.count())
        .select_from(participants)
        .where(participants.season_id == season.id, participants.player_id == player_id)
    )
    games = session.scalar(count) or 0
    return next(((games, threshold) for threshold in GIFT_THRESHOLDS if games < threshold), None)


def get_envelope(session: Session, gift_id: int) -> SeasonGift | None:
    """Look up a mystery envelope by its persistent id."""
    return session.scalar(
        select(SeasonGift)
        .join(SeasonSchedule)
        .where(
            SeasonGift.id == gift_id,
            SeasonGift.source == _SOURCE,
            SeasonSchedule.run_id == RUN_ID,
        )
    )


def recipients(session: Session, season_id: int, sender_id: int) -> list[int]:
    """List other participants eligible for further live membership checking."""
    return list(
        session.scalars(
            select(SeasonGameParticipant.player_id)
            .where(
                SeasonGameParticipant.season_id == season_id,
                SeasonGameParticipant.player_id != sender_id,
            )
            .distinct()
            .order_by(SeasonGameParticipant.player_id)
        )
    )


def _lock_outgoing(session: Session, gift_id: int, sender_id: int) -> SeasonGift | None:
    gift = get_envelope(session, gift_id)
    if gift is None or gift.sender_id != sender_id:
        return None
    season = progress.lock_season(session, gift.season_id)
    if season is None or season.run_id != RUN_ID:
        return None
    return session.get(SeasonGift, gift_id, with_for_update=True, populate_existing=True)


def send(
    session: Session, gift_id: int, sender_id: int, target: GiftTarget
) -> GiftSent | GiftRefusal:
    """Assign the envelope once after validating its owner and the participating recipient."""
    gift = _lock_outgoing(session, gift_id, sender_id)
    if gift is None:
        return GiftRefusal.UNAVAILABLE
    if gift.recipient_id is not None:
        return GiftSent(gift.recipient_id, changed=False)
    recipient_id = target.player_id
    eligible = (
        target.member
        and recipient_id != sender_id
        and session.scalar(
            select(SeasonGameParticipant.player_id)
            .where(
                SeasonGameParticipant.season_id == gift.season_id,
                SeasonGameParticipant.player_id == recipient_id,
            )
            .limit(1)
        )
    )
    if not eligible:
        return GiftRefusal.RECIPIENT
    stored = gift_envelopes.send(session, gift_id, sender_id, recipient_id)
    if stored is None or stored.recipient_id is None:
        return GiftRefusal.UNAVAILABLE
    logger.info(
        "sent mystery gift {gift_id} to {recipient_id}",
        gift_id=gift_id,
        recipient_id=recipient_id,
        season_id=gift.season_id,
    )
    return GiftSent(stored.recipient_id, changed=True)


def _outcome(session: Session, gift: SeasonGift, season: SeasonSchedule, now: datetime) -> str:
    owned = set(
        session.scalars(
            select(OwnedItem.item_id)
            .where(
                OwnedItem.player_id == gift.recipient_id,
                OwnedItem.item_id.in_([reward.item_id for reward in GIFT_REWARDS]),
            )
            .with_for_update()
        )
    )
    status = season.status if now < as_utc(season.end_at) else SeasonStatus.CLOSING
    prize = pick_prize(frozenset(r.key for r in GIFT_REWARDS if r.item_id in owned), status)
    return next((r.item_id for r in GIFT_REWARDS if r.key == prize.key), prize.key)


def _deliver(session: Session, player_id: int, season: SeasonSchedule, item_id: str) -> None:
    if item_id == _ORNAMENT:
        return
    if item_id == _COINS:
        player = session.get_one(Player, player_id)
        entry = wallet.LedgerEntry(CurrencyReason.SEASON_GIFT, season_id=season.id, coins=True)
        wallet.credit(session, player, EXHAUSTED_COIN_AWARD, entry)
        return
    if not inventory.grant(
        session, player_id, inventory.ItemGrant(item_id, ItemSource.GIFT, season.id)
    ):
        msg = f"gift selected an owned collectible {item_id}"
        raise RuntimeError(msg)


def _award(
    session: Session,
    season: SeasonSchedule,
    gift: SeasonGift,
    player_id: int,
    now: datetime,
) -> dict[str, Any]:
    key = _outcome(session, gift, season, now)
    _deliver(session, player_id, season, key)
    logger.info(
        "opened mystery gift {gift_id} with {item_id}",
        gift_id=gift.id,
        item_id=key,
        season_id=season.id,
    )
    return {
        "key": key,
        "serial": gift.id if key == _ORNAMENT else None,
        "item_id": key if key not in (_ORNAMENT, _COINS) else None,
    }


def open_received(
    session: Session,
    gift_id: int,
    player_id: int,
    now: datetime,
) -> GiftOpened | GiftRefusal:
    """Commit a received envelope's outcome with its reward in the caller's transaction."""
    gift = get_envelope(session, gift_id)
    if gift is None:
        return GiftRefusal.UNAVAILABLE
    award = partial(_award, player_id=player_id, now=now)
    gift = gift_envelopes.open_envelope(session, gift_id, player_id, award)
    if gift is None or gift.outcome is None:
        return GiftRefusal.UNAVAILABLE
    return GiftOpened(gift.sender_id, GiftPrize(gift.outcome["key"], gift.outcome["serial"]))
