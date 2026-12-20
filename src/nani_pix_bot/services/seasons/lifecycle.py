"""A season's way through its states (seasons spec §1): scheduled → active
at start_at, active → closing at end_at, closing → ended once none of its
tagged games is still running. `advance` does every step that's due in one
pass, which is also the catch-up after downtime."""

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import EventType, GameStatus, OutboxKind, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season import SeasonResult, SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import events, ny27_reward_events, players
from nani_pix_bot.services.achievements import engine, outbox
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.events import LoggedEvent, as_utc
from nani_pix_bot.services.rooms.integration import finalize_clubroom
from nani_pix_bot.services.seasons import (
    conversion,
    dispatch,
    event_day,
    finale,
    hexes,
    schedule,
    story_store,
    xp,
)

_RUNNING = (GameStatus.ACTIVE, GameStatus.VOTING)


@dataclass(frozen=True)
class Transition:
    season_id: int
    run_id: str
    status: SeasonStatus


def _running_games(session: Session, row: SeasonSchedule) -> int:
    conditions = (Game.season_id == row.id, Game.status.in_(_RUNNING))
    if dispatch.tracks(row.run_id):
        # A concurrent completion may have committed after our first read.
        return len(session.scalars(select(Game.id).where(*conditions).with_for_update()).all())
    return session.scalar(select(func.count(Game.id)).where(*conditions)) or 0


def _move(row: SeasonSchedule, status: SeasonStatus) -> Transition:
    row.status = status
    logger.info(
        "season {run_id} is now {status}",
        run_id=row.run_id,
        status=status.value,
        season_id=row.id,
    )
    return Transition(row.id, row.run_id, status)


def _log_frozen(session: Session, row: SeasonSchedule, standings: list[xp.Placed]) -> None:
    """One line on what the podium froze: how many results, and who is #1
    (`winner_ids`: always a list, everyone tied for first; empty when
    nobody scored)."""
    top = [p for p in standings if p.rank == 1]
    if not top:
        logger.info(
            "season {run_id} froze 0 results — nobody scored",
            run_id=row.run_id,
            results=0,
            winner_ids=[],
            season_id=row.id,
        )
        return
    winner = ", ".join(players.describe_player_id(session, p.player_id) for p in top)
    logger.info(
        "season {run_id} froze {results} result(s) — #1: {winner} with {xp} XP",
        run_id=row.run_id,
        results=len(standings),
        winner=winner,
        winner_ids=[p.player_id for p in top],
        xp=top[0].xp,
        season_id=row.id,
    )


def _announce_end(session: Session, row: SeasonSchedule, standings: list[xp.Placed]) -> None:
    """One SEASON_ENDED event per ranked player, for the achievements."""
    for placed in standings:
        events.emit(
            session,
            EventType.SEASON_ENDED,
            events.Involved(actor_id=placed.player_id),
            season_id=row.id,
            run_id=row.run_id,
            rank=placed.rank,
            xp=placed.xp,
        )
    logger.info(
        "announced the season's end to {players} ranked players",
        players=len(standings),
        season_id=row.id,
        run_id=row.run_id,
    )


def _convert_coins(session: Session, row: SeasonSchedule) -> None:
    run = registry.get(row.run_id)
    if run is None:
        logger.error(
            "season {run_id} ended with an unloadable run — leftover coins not converted",
            run_id=row.run_id,
            season_id=row.id,
        )
        return
    done = conversion.convert(session, row, run, for_update=dispatch.tracks(row.run_id))
    logger.info(
        "season {run_id} converted {coins} 🪙 into {currency} 💠 for {players} player(s)",
        run_id=row.run_id,
        coins=done.coins,
        currency=done.currency,
        players=done.players,
        season_id=row.id,
    )


def _finalize(session: Session, row: SeasonSchedule, now: datetime) -> Transition:
    standings = xp.standings(session, row.id, for_update=dispatch.tracks(row.run_id))
    for placed in standings:
        session.add(
            SeasonResult(
                season_id=row.id, player_id=placed.player_id, rank=placed.rank, xp=placed.xp
            )
        )
    row.ended_at = now
    hexes.cancel_open(session, row.id, now)
    session.flush()
    _log_frozen(session, row, standings)
    # A season ending mid-parade closes it before its own end post.
    event_day.enqueue_due(session, row, now, finalizing=True)
    # Queued before SEASON_ENDED so the end post leads its podium/Veteran
    # unlocks; it reads the conversion back from the ledger when it's posted.
    outbox.enqueue_season(session, OutboxKind.SEASON_END, row.id)
    batch = (
        engine.digest(session, None, independent=True) if row.run_id == RUN_ID else nullcontext()
    )
    with batch:
        ny27_reward_events.on_close(session, row, {p.player_id: p.rank for p in standings}, now)
        _announce_end(session, row, standings)
        _convert_coins(session, row)
    finalize_clubroom(session, row, now)
    finale.freeze_archive(session, row, now)
    return _move(row, SeasonStatus.ENDED)


def advance(session: Session, now: datetime) -> list[Transition]:
    row = schedule.current(session, for_update=True)
    done: list[Transition] = []
    if row is None:
        return done
    if row.status == SeasonStatus.SCHEDULED and as_utc(row.start_at) <= now:
        row.started_at = now
        done.append(_move(row, SeasonStatus.ACTIVE))
        outbox.enqueue_season(session, OutboxKind.SEASON_START, row.id)
    if row.status == SeasonStatus.ACTIVE and as_utc(row.end_at) <= now:
        done.append(_move(row, SeasonStatus.CLOSING))
    if row.status in (SeasonStatus.ACTIVE, SeasonStatus.CLOSING):
        event_day.enqueue_due(session, row, now)
        story_store.advance(session, row, now)
    if row.status == SeasonStatus.CLOSING:
        running = _running_games(session, row)
        if running:
            logger.info(
                "season {run_id} waits for {running} running game(s) before it ends",
                run_id=row.run_id,
                running=running,
                season_id=row.id,
            )
        else:
            done.append(_finalize(session, row, now))
    return done


def next_boundary(session: Session, now: datetime | None = None) -> datetime | None:
    """Return the next scheduled transition, including story gates during closing."""
    row = schedule.current(session)
    if row is None:
        return None
    if row.status == SeasonStatus.SCHEDULED:
        return as_utc(row.start_at)
    current = now or datetime.now(UTC)
    story_edge = story_store.next_boundary(session, row, current)
    if row.status == SeasonStatus.ACTIVE:
        event_edge = event_day.next_boundary(session, row, current)
        return min(
            edge for edge in (as_utc(row.end_at), event_edge, story_edge) if edge is not None
        )
    return story_edge


def on_game_ended(session: Session, event: LoggedEvent) -> None:
    if event.event_type not in (EventType.GAME_WON, EventType.GAME_UNSOLVED):
        return
    game = session.get(Game, event.game_id) if event.game_id is not None else None
    if game is None or game.season_id is None:
        return
    row = session.get(SeasonSchedule, game.season_id)
    if row is not None and row.status == SeasonStatus.CLOSING:
        advance(session, event.occurred_at)


def podium(session: Session, season_id: int) -> list[SeasonResult]:
    stmt = (
        select(SeasonResult)
        .where(SeasonResult.season_id == season_id)
        .order_by(SeasonResult.rank, SeasonResult.player_id)
    )
    return list(session.scalars(stmt))
