"""Natural completion ordinals and distinct human participation."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import EventType
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season_progress import (
    PlayerProgress,
    SeasonGameCompletion,
    SeasonGameParticipant,
)
from nani_pix_bot.services import game_activity
from nani_pix_bot.services.events import LoggedEvent, as_utc

__all__ = ["companions_for_game"]


@dataclass(frozen=True)
class Settlement:
    """The entitlements that became available on this result."""

    completion: SeasonGameCompletion
    first_completion: bool
    new_participants: tuple[int, ...] = ()
    first_win: bool = False


def capture_companions(session: Session, game: Game) -> None:
    """Store the choices of all equipped players, including future guessers."""
    rows = session.execute(
        select(PlayerProgress.player_id, PlayerProgress.data).where(
            PlayerProgress.kind == "equipment", PlayerProgress.key == "companion"
        )
    )
    game.season_companions = {
        str(pid): item for pid, data in rows if isinstance(item := data.get("item_id"), str)
    }


def companions_for_game(session: Session, season_id: int, game_id: int) -> dict[int, str]:
    """Return the equipped companions credited in a completed game."""
    stmt = select(SeasonGameParticipant.player_id, SeasonGameParticipant.companion_key).where(
        SeasonGameParticipant.season_id == season_id,
        SeasonGameParticipant.game_id == game_id,
    )
    return {
        player: companion for player, companion in session.execute(stmt) if companion is not None
    }


def _next_ordinal(session: Session, season_id: int) -> int:
    stmt = (
        select(SeasonGameCompletion.ordinal)
        .where(SeasonGameCompletion.season_id == season_id)
        .order_by(SeasonGameCompletion.ordinal.desc())
        .limit(1)
        .with_for_update()
    )
    return (session.scalar(stmt) or 0) + 1


def credit_players(session: Session, game: Game, season_id: int) -> tuple[int, ...]:
    """Insert only missing participation receipts under the season lock."""
    host = None if game.bot_hosted else game.starter_id
    existing = select(SeasonGameParticipant.player_id).where(
        SeasonGameParticipant.season_id == season_id, SeasonGameParticipant.game_id == game.id
    )
    ids = game_activity.participants(session, game) - set(
        session.scalars(existing.with_for_update())
    )
    companions = game.season_companions or {}
    for pid in sorted(ids):
        session.add(
            SeasonGameParticipant(
                season_id=season_id,
                game_id=game.id,
                player_id=pid,
                hosted=pid == host,
                companion_key=companions.get(str(pid)),
            )
        )
    return tuple(sorted(ids))


def settle(session: Session, game: Game, season_id: int, event: LoggedEvent) -> Settlement:
    """Settle a terminal result while holding the schedule lock."""
    row = session.get(SeasonGameCompletion, (season_id, game.id), with_for_update=True)
    won = event.event_type is EventType.GAME_WON
    if row is not None:
        first_win = won and row.first_win_at is None
        if first_win:
            row.first_win_at = event.occurred_at
        return Settlement(row, first_completion=False, first_win=first_win)
    row = SeasonGameCompletion(
        season_id=season_id,
        game_id=game.id,
        ordinal=_next_ordinal(session, season_id),
        completed_at=as_utc(game.ended_at or event.occurred_at),
        first_win_at=event.occurred_at if won else None,
    )
    session.add(row)
    session.flush()
    return Settlement(row, True, credit_players(session, game, season_id), won)
