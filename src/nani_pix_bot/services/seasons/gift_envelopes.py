"""Ownership and transactional transitions for repeatable gift envelopes."""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGift
from nani_pix_bot.services.achievements import engine, newyear, newyear_actions
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.seasons.progress import lock_season

__all__ = ["GiftSource", "issue", "open_envelope", "send"]


@dataclass(frozen=True)
class GiftSource:
    """The award action identifying one earned envelope."""

    season_id: int
    sender_id: int
    kind: str
    key: str


def issue(session: Session, source: GiftSource) -> SeasonGift:
    """Issue or recover the original envelope for a source action."""
    lock_season(session, source.season_id)
    stmt = (
        select(SeasonGift)
        .where(
            SeasonGift.season_id == source.season_id,
            SeasonGift.source == source.kind,
            SeasonGift.source_key == source.key,
        )
        .with_for_update()
    )
    row = session.scalar(stmt)
    if row is not None:
        if row.sender_id != source.sender_id:
            raise ValueError(f"gift source {source.key!r} belongs to another player")
        return row
    row = SeasonGift(
        season_id=source.season_id,
        sender_id=source.sender_id,
        source=source.kind,
        source_key=source.key,
    )
    session.add(row)
    session.flush()
    return row


def _lock_gift(session: Session, gift_id: int) -> tuple[SeasonSchedule, SeasonGift] | None:
    gift = session.get(SeasonGift, gift_id)
    if gift is None:
        return None
    season = lock_season(session, gift.season_id)
    gift = session.get(SeasonGift, gift_id, populate_existing=True, with_for_update=True)
    return (season, gift) if season is not None and gift is not None else None


def send(session: Session, gift_id: int, sender_id: int, recipient_id: int) -> SeasonGift | None:
    """Bind a recipient once and return the stored delivery on a retry."""
    locked = _lock_gift(session, gift_id)
    if locked is None:
        return None
    season, gift = locked
    if gift.sender_id != sender_id or recipient_id == sender_id:
        return None
    if gift.recipient_id is None:
        gift.recipient_id = recipient_id
        session.flush()
        if season.run_id == RUN_ID:
            action = newyear.Action(season.id, "gift_send", gift.id)
            newyear.record_action(
                session, action, newyear_actions.gift_sent(sender_id, recipient_id, gift.id)
            )
    return gift


def open_envelope(
    session: Session,
    gift_id: int,
    recipient_id: int,
    award: Callable[[Session, SeasonSchedule, SeasonGift], dict[str, Any]],
) -> SeasonGift | None:
    """Apply the feature's award once and store its replay data in the same transaction."""
    locked = _lock_gift(session, gift_id)
    if locked is None:
        return None
    season, gift = locked
    if gift.recipient_id != recipient_id:
        return None
    if gift.opened_at is None:
        _open(session, season, gift, award)
    return gift


def _open(
    session: Session,
    season: SeasonSchedule,
    gift: SeasonGift,
    award: Callable[[Session, SeasonSchedule, SeasonGift], dict[str, Any]],
) -> None:
    with engine.digest(session, None) if season.run_id == RUN_ID else nullcontext():
        outcome = award(session, season, gift)
        gift.outcome = outcome
        item_id = outcome.get("item_id")
        gift.item_id = item_id if isinstance(item_id, str) else None
        gift.opened_at = datetime.now(UTC)
        session.flush()
        if season.run_id == RUN_ID and gift.recipient_id is not None:
            action = newyear.Action(season.id, "gift_open", gift.id)
            newyear.record_action(
                session, action, {gift.recipient_id: newyear_actions.gift_opened()}
            )
