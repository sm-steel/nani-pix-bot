"""The announcement outbox's service side: queue, list, settle."""

from collections.abc import Sequence
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import OutboxKind

MAX_ATTEMPTS = 3


def _add(session: Session, row: AnnouncementOutbox) -> AnnouncementOutbox:
    session.add(row)
    session.flush()
    logger.debug("queued {kind} announcement {outbox_id}", kind=row.kind, outbox_id=row.id)
    return row


def enqueue_unlock(session: Session, grant_id: int, batch_id: int | None) -> AnnouncementOutbox:
    row = AnnouncementOutbox(
        kind=OutboxKind.UNLOCK, payload={"grant_id": grant_id}, batch_id=batch_id
    )
    return _add(session, row)


def enqueue_newyear_unlocks(session: Session, grant_ids: list[int], game_id: int | None) -> None:
    """Queue grants without mutating a row the drain may already have read."""
    if grant_ids:
        _add(
            session,
            AnnouncementOutbox(
                kind=OutboxKind.NY27_UNLOCKS, payload={"grant_ids": grant_ids}, batch_id=game_id
            ),
        )


def pending_newyear_game(session: Session, game_id: int) -> list[AnnouncementOutbox]:
    """All pending digest rows for one game, even across a drain's page boundary."""
    stmt = (
        select(AnnouncementOutbox)
        .where(
            AnnouncementOutbox.kind == OutboxKind.NY27_UNLOCKS,
            AnnouncementOutbox.batch_id == game_id,
            AnnouncementOutbox.attempts < MAX_ATTEMPTS,
            AnnouncementOutbox.posted_at.is_(None),
        )
        .order_by(AnnouncementOutbox.id)
    )
    return list(session.scalars(stmt))


def enqueue_period_summary(
    session: Session, period_type: str, period_key: str
) -> AnnouncementOutbox:
    payload = {"period_type": period_type, "period_key": period_key}
    return _add(session, AnnouncementOutbox(kind=OutboxKind.PERIOD_SUMMARY, payload=payload))


def enqueue_season(session: Session, kind: OutboxKind, season_id: int) -> AnnouncementOutbox:
    return _add(session, AnnouncementOutbox(kind=kind, payload={"season_id": season_id}))


def enqueue_tier(
    session: Session, season_id: int, player_id: int, granted: list[dict]
) -> AnnouncementOutbox:
    """One DM for everything a sync granted: [{"tier", "premium", "new"}]."""
    payload = {"season_id": season_id, "player_id": player_id, "granted": granted}
    return _add(session, AnnouncementOutbox(kind=OutboxKind.SEASON_TIER, payload=payload))


def enqueue_pass_done(session: Session, season_id: int, player_id: int) -> AnnouncementOutbox:
    payload = {"season_id": season_id, "player_id": player_id}
    return _add(session, AnnouncementOutbox(kind=OutboxKind.SEASON_COMPLETE, payload=payload))


def enqueue_objective(
    session: Session, season_id: int, player_id: int, key: str
) -> AnnouncementOutbox:
    """The DM for one completed season objective (services/seasons/objectives.py)."""
    payload = {"season_id": season_id, "player_id": player_id, "objective": key}
    return _add(session, AnnouncementOutbox(kind=OutboxKind.SEASON_OBJECTIVE, payload=payload))


def enqueue_hex_notice(session: Session, hex_id: int, notice: str) -> AnnouncementOutbox:
    """The topic post for a hex going off: notice is "triggered" (the only one; an
    omikuji self-prank is shown by the omikuji card from /omikuji)."""
    payload = {"hex_id": hex_id, "notice": notice}
    return _add(session, AnnouncementOutbox(kind=OutboxKind.HEX_NOTICE, payload=payload))


def enqueue_goal(session: Session, kind: OutboxKind, payload: dict) -> AnnouncementOutbox:
    """A group-goal post: GOAL_MILESTONE {season_id, milestone}, GOAL_REACHED
    {season_id, players, candles} or GOAL_BOSS {season_id, game_id}."""
    return _add(session, AnnouncementOutbox(kind=kind, payload=payload))


def enqueue_social(session: Session, kind: OutboxKind, game_id: int, changes: dict) -> None:
    """Keep one public social summary per game, merging corrections while queued."""
    row = session.scalars(
        select(AnnouncementOutbox)
        .where(
            AnnouncementOutbox.kind == kind,
            AnnouncementOutbox.batch_id == -game_id,
            AnnouncementOutbox.posted_at.is_(None),
            AnnouncementOutbox.attempts < MAX_ATTEMPTS,
        )
        .with_for_update()
    ).one_or_none()
    if row is None:
        _add(session, AnnouncementOutbox(kind=kind, batch_id=-game_id, payload=changes))
    else:
        payload = dict(row.payload)
        for player, new in changes.items():
            old = payload.get(player, {})
            payload[player] = {key: old.get(key, []) + value for key, value in new.items()}
        row.payload = payload


def pending(
    session: Session, limit: int, *, now: datetime | None = None
) -> list[AnnouncementOutbox]:
    # Filter before LIMIT so a future teaser never holds up a later game result.
    due = func.coalesce(AnnouncementOutbox.payload["teaser_at"].as_integer(), 0)
    stmt = (
        select(AnnouncementOutbox)
        .where(AnnouncementOutbox.posted_at.is_(None), AnnouncementOutbox.attempts < MAX_ATTEMPTS)
        .where(due <= int((now or datetime.now(UTC)).timestamp()))
        .order_by(AnnouncementOutbox.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def _rows(session: Session, ids: Sequence[int]) -> list[AnnouncementOutbox]:
    return list(session.scalars(select(AnnouncementOutbox).where(AnnouncementOutbox.id.in_(ids))))


def mark_posted(session: Session, ids: Sequence[int]) -> None:
    now = datetime.now(UTC)
    for row in _rows(session, ids):
        row.posted_at = now


def mark_failed(session: Session, ids: Sequence[int]) -> None:
    for row in _rows(session, ids):
        row.attempts += 1
        if row.attempts >= MAX_ATTEMPTS:
            logger.error(
                "announcement {outbox_id} failed {attempts} times — giving up",
                outbox_id=row.id,
                attempts=row.attempts,
            )
