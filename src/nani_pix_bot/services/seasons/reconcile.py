"""Reconcile missing New Year participation before the first natural milestone."""

import argparse
import os
from collections import Counter

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nani_pix_bot import db
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import EventType, GameStatus, SeasonStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.services import events, ny27_reward_events
from nani_pix_bot.services.achievements import engine, newyear_games
from nani_pix_bot.services.ny27_social import progress as social
from nani_pix_bot.services.ny27_social.catalogue import RUN_ID
from nani_pix_bot.services.rooms.integration import core_clubroom
from nani_pix_bot.services.seasons import (
    newyear_progress,
    objectives,
    participation,
    schedule,
    story_store,
)
from nani_pix_bot.services.seasons.dispatch import SeasonEvent


def _result(session: Session, game: Game) -> events.LoggedEvent:
    kind = {GameStatus.WON: EventType.GAME_WON, GameStatus.UNSOLVED: EventType.GAME_UNSOLVED}
    stmt = (
        select(EventLog)
        .where(EventLog.game_id == game.id, EventLog.event_type == kind[game.status])
        .order_by(EventLog.id)
        .limit(1)
    )
    return events.to_event(session.scalars(stmt).one())


def _apply(session: Session, payload: SeasonEvent, result: SeasonGameCompletion) -> None:
    game, season = payload.game, payload.season
    participants = session.scalars(
        select(SeasonGameParticipant).where(
            SeasonGameParticipant.season_id == season.id,
            SeasonGameParticipant.game_id == game.id,
            SeasonGameParticipant.player_id.in_(payload.new_participants),
        )
    )
    settled = newyear_games.Settlement(game, result, payload.event, participants, game.glitch_key)
    with events.transactional_delivery(session), engine.digest(session, game.id):
        social.on_season_event(session, payload)
        newyear_games.on_game_completed(session, settled, backfill=True)
        ny27_reward_events.on_event(session, payload)
        story_store.on_event(session, payload)
        room = core_clubroom()
        if room is None:
            raise RuntimeError("New Year room rewards unavailable")
        room.on_event(session, payload)
        for pid in payload.new_participants:
            counts = newyear_progress.objective_counts(session, season, pid)
            objectives.sync_progress(
                session, season, session.get_one(Player, pid), objectives.Progress(counts, game.id)
            )


def missing_participation(session: Session) -> dict[int, tuple[int, ...]]:
    """Apply missing personal rewards in finish order without replaying wins or game payouts."""
    season = schedule.current(session, for_update=True)
    if season is None or season.run_id != RUN_ID or season.status != SeasonStatus.ACTIVE:
        raise ValueError("Expected an active New Year season")
    if story_store.read_progress(session, season.id, lock=True).games >= 80:
        raise ValueError("Natural milestone rewards require separate reconciliation")
    stmt = (
        select(SeasonGameCompletion)
        .where(SeasonGameCompletion.season_id == season.id)
        .order_by(SeasonGameCompletion.ordinal)
    )
    changes = {}
    for result in session.scalars(stmt):
        game = session.get_one(Game, result.game_id)
        if game.season_id != season.id:
            raise ValueError("Game and completion seasons differ")
        added = participation.credit_players(session, game, season.id)
        if added:
            session.flush()
            payload = SeasonEvent(season, game, _result(session, game), result, added)
            _apply(session, payload, result)
            changes[game.id] = added
    return changes


def _run(session: Session, expected: int | None) -> dict:
    last_post = session.scalar(select(func.max(AnnouncementOutbox.id))) or 0
    last_grant = session.scalar(select(func.max(AchievementGrant.id))) or 0
    changes = missing_participation(session)
    count = sum(map(len, changes.values()))
    if expected is not None and count != expected:
        raise ValueError(f"Expected {expected} missing participations, found {count}")
    session.flush()
    if missing_participation(session):
        raise RuntimeError("Reconciliation did not converge")
    posts = list(
        session.scalars(select(AnnouncementOutbox).where(AnnouncementOutbox.id > last_post))
    )
    grants = list(session.scalars(select(AchievementGrant).where(AchievementGrant.id > last_grant)))
    return {
        "games": sorted(changes),
        "players": len({pid for group in changes.values() for pid in group}),
        "participations": count,
        "achievements": len(grants),
        "points": sum(grant.points for grant in grants),
        "pixels": sum(grant.reward for grant in grants),
        "announcements": dict(Counter(post.kind for post in posts)),
        "post_ids": sorted(post.id for post in posts),
    }


def main() -> None:
    """Preview by default. Commit only the reviewed number of missing participations."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply-count", type=int)
    expected = parser.parse_args().apply_count
    logger.remove()
    factory = db.make_session_factory(db.get_engine(os.environ["DATABASE_URL"]))
    with factory() as session:
        summary = _run(session, expected)
        if expected is not None:
            session.commit()
        else:
            session.rollback()
    print("Committed" if expected is not None else "Preview", summary)


if __name__ == "__main__":
    main()
