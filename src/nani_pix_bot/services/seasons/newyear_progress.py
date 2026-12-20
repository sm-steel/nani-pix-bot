"""New Year participation from completed tagged games."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import EventType
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons.definition import SnapshotGoalKind
from nani_pix_bot.services import events, settings
from nani_pix_bot.services.ny27_gifts import RUN_ID
from nani_pix_bot.services.seasons import progress, season_history

_FRIEND_POINTS = 12
_FRIENDS = ("nani", "hina", "rei", "souta")
_ALBUM_IDS = tuple(f"{RUN_ID}/album_card.{number:02}" for number in range(1, 37))


def participated(session: Session, season_id: int, player_id: int) -> bool:
    """Whether the player has a credited participation."""
    credited = (
        select(SeasonGameParticipant.game_id)
        .where(
            SeasonGameParticipant.season_id == season_id,
            SeasonGameParticipant.player_id == player_id,
        )
        .limit(1)
    )
    return session.scalar(credited) is not None


def players_in(session: Session, game: Game) -> set[int]:
    """Check credited participants and the winner's separate win entitlements."""
    stmt = (
        select(SeasonGameParticipant.player_id)
        .where(
            SeasonGameParticipant.season_id == game.season_id,
            SeasonGameParticipant.game_id == game.id,
        )
        .with_for_update()
    )
    ids = set(session.scalars(stmt))
    if game.winner_id is not None:
        ids.add(game.winner_id)
    return ids


def _won_games(session: Session, season_id: int, player_id: int) -> dict[int, str | None]:
    stmt = (
        select(Game.id, Game.glitch_key)
        .join(SeasonGameCompletion, SeasonGameCompletion.game_id == Game.id)
        .where(
            SeasonGameCompletion.season_id == season_id,
            SeasonGameCompletion.first_win_at.is_not(None),
            Game.winner_id == player_id,
        )
    )
    if events.in_transactional_delivery(session):
        stmt = stmt.with_for_update()
    return dict(session.execute(stmt).tuples().all())


def game_counts(
    session: Session, season: SeasonSchedule, player_id: int
) -> dict[SnapshotGoalKind, int]:
    """Read participation and companion counts from settled game receipts."""
    stmt = (
        select(
            SeasonGameCompletion.completed_at,
            SeasonGameParticipant.hosted,
            SeasonGameParticipant.companion_key,
        )
        .join(
            SeasonGameParticipant,
            (
                (SeasonGameCompletion.season_id == SeasonGameParticipant.season_id)
                & (SeasonGameCompletion.game_id == SeasonGameParticipant.game_id)
            ),
        )
        .where(
            SeasonGameParticipant.season_id == season.id,
            SeasonGameParticipant.player_id == player_id,
        )
    )
    if events.in_transactional_delivery(session):
        stmt = stmt.with_for_update()
    games = session.execute(stmt).all()
    timezone = settings.get_group_timezone(session)
    days = {events.as_utc(at).astimezone(timezone).date() for at, _, _ in games}
    history = season_history.for_player(session, season, player_id)
    wins = _won_games(session, season.id, player_id)
    early = {
        e.game_id
        for e in history.mine(EventType.GAME_WON)
        if e.game_id in wins and e.data.get("stage") in (1, 2) and not e.data.get("hard_mode")
    }
    return {
        SnapshotGoalKind.COMPLETED_PARTICIPATIONS: len(games),
        SnapshotGoalKind.COMPLETED_HOSTS: sum(hosted for _, hosted, _ in games),
        SnapshotGoalKind.EARLY_WINS: len(early),
        SnapshotGoalKind.GLITCH_WINS: sum(glitch is not None for glitch in wins.values()),
        SnapshotGoalKind.COMPLETED_DAYS: len(days),
        SnapshotGoalKind.PET_GAMES: sum(companion is not None for _, _, companion in games),
    }


def _album_count(session: Session, season_id: int, player_id: int) -> int:
    stmt = (
        select(func.count())
        .select_from(OwnedItem)
        .where(
            OwnedItem.player_id == player_id,
            OwnedItem.season_id == season_id,
            OwnedItem.item_id.in_(_ALBUM_IDS),
        )
    )
    return session.scalar(stmt) or 0


def objective_counts(
    session: Session, season: SeasonSchedule, player_id: int
) -> dict[SnapshotGoalKind, int]:
    """Combine gameplay receipts with the Story, Rooms and Social progress."""
    room = progress.get_progress(session, player_id, "objectives", f"{season.id}/room_saves")
    friendship = progress.get_progress(session, player_id, "friendship", "club")
    points = friendship.data if friendship is not None else {}
    return {
        **game_counts(session, season, player_id),
        SnapshotGoalKind.ALBUM_CARDS: _album_count(session, season.id, player_id),
        SnapshotGoalKind.ROOM_SAVES: int(room is not None and room.data.get("count") == 1),
        SnapshotGoalKind.FRIENDSHIPS: sum(points.get(key, 0) >= _FRIEND_POINTS for key in _FRIENDS),
    }
