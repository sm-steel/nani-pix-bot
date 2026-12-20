"""Transactional claims, player state and immutable replay inputs."""

from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import PlayerProgress, SeasonClaim, SeasonSnapshot

__all__ = ["claim", "get_progress", "list_progress", "lock_progress", "save_progress", "snapshot"]


def lock_season(session: Session, season_id: int) -> SeasonSchedule | None:
    """Serialize event dispatch, claims and finalization within one schedule."""
    return session.get(SeasonSchedule, season_id, populate_existing=True, with_for_update=True)


def claim(session: Session, season_id: int, kind: str, key: str) -> bool:
    """Create a once-only claim in the caller's transaction."""
    lock_season(session, season_id)
    taken = select(SeasonClaim.claimed_at).where(
        SeasonClaim.season_id == season_id,
        SeasonClaim.kind == kind,
        SeasonClaim.key == key,
    )
    if session.scalar(taken.with_for_update()) is not None:
        return False
    session.add(SeasonClaim(season_id=season_id, kind=kind, key=key))
    session.flush()
    return True


def get_progress(session: Session, player_id: int, kind: str, key: str) -> PlayerProgress | None:
    """Read one permanent feature value."""
    return session.get(PlayerProgress, (player_id, kind, key))


def lock_progress(session: Session, player_id: int, kind: str, key: str) -> PlayerProgress | None:
    """Lock before a feature reads and derives a replacement value."""
    session.get(Player, player_id, with_for_update=True)
    return session.get(
        PlayerProgress,
        (player_id, kind, key),
        populate_existing=True,
        with_for_update=True,
    )


def save_progress(
    session: Session, player_id: int, kind: str, key: str, data: dict[str, Any]
) -> PlayerProgress:
    """Replace one feature value in the caller's transaction."""
    from nani_pix_bot.services.achievements import newyear_rooms

    season = newyear_rooms.earning_season(session, player_id, (kind, key), data)
    row = lock_progress(session, player_id, kind, key)
    previous = row.data if row is not None else {}
    if row is None:
        row = PlayerProgress(player_id=player_id, kind=kind, key=key)
        session.add(row)
    row.data = deepcopy(data)
    session.flush()
    if season is not None:
        newyear_rooms.on_saved(session, season, row, previous)
    return row


def list_progress(session: Session, player_id: int, kind: str) -> list[PlayerProgress]:
    """List a player's feature entries, most recently updated first."""
    stmt = (
        select(PlayerProgress)
        .where(
            PlayerProgress.player_id == player_id,
            PlayerProgress.kind == kind,
        )
        .order_by(PlayerProgress.updated_at.desc(), PlayerProgress.key)
    )
    return list(session.scalars(stmt))


def snapshot(session: Session, season_id: int, kind: str, key: str, data: dict[str, Any]) -> bool:
    """Freeze replay inputs once, leaving the original data on retries."""
    lock_season(session, season_id)
    if session.get(SeasonSnapshot, (season_id, kind, key), with_for_update=True) is not None:
        return False
    session.add(SeasonSnapshot(season_id=season_id, kind=kind, key=key, data=deepcopy(data)))
    session.flush()
    return True
