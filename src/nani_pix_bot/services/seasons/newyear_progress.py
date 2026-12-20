"""New Year participation from completed tagged games."""

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import EventType, GameStatus
from nani_pix_bot.models.game import Game, bot_hosted_clause
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons.definition import SnapshotGoalKind
from nani_pix_bot.services import events, settings
from nani_pix_bot.services.seasons import season_history


def _completed(season_id: int) -> ColumnElement[bool]:
    return and_(Game.season_id == season_id, Game.status.in_((GameStatus.WON, GameStatus.UNSOLVED)))


def _participated(player_id: int) -> ColumnElement[bool]:
    guessed = (
        select(GameGuess.id)
        .where(GameGuess.game_id == Game.id, GameGuess.player_id == player_id)
        .exists()
    )
    return or_(and_(Game.starter_id == player_id, ~bot_hosted_clause()), guessed)


def participated(session: Session, season_id: int, player_id: int) -> bool:
    """Whether the player hosted or guessed in a qualifying game."""
    completed = select(Game.id).where(_completed(season_id), _participated(player_id))
    return bool(session.scalar(select(completed.exists())))


def players_in(session: Session, game: Game) -> set[int]:
    """The distinct human host and guessers to check at settlement."""
    ids = set(session.scalars(select(GameGuess.player_id).where(GameGuess.game_id == game.id)))
    if not game.bot_hosted:
        ids.add(game.starter_id)
    if game.winner_id is not None:
        ids.add(game.winner_id)
    return ids


def game_counts(
    session: Session, season: SeasonSchedule, player_id: int
) -> dict[SnapshotGoalKind, int]:
    """Counts available from gameplay before other New Year features contribute."""
    stmt = select(Game).where(_completed(season.id), _participated(player_id))
    games = list(session.scalars(stmt))
    timezone = settings.get_group_timezone(session)
    days = {events.as_utc(g.ended_at).astimezone(timezone).date() for g in games if g.ended_at}
    history = season_history.for_player(session, season, player_id)
    early = {
        e.game_id
        for e in history.mine(EventType.GAME_WON)
        if e.data.get("stage") in (1, 2) and not e.data.get("hard_mode")
    }
    hosted = sum(g.starter_id == player_id and not g.bot_hosted for g in games)
    glitch_wins = sum(
        g.winner_id == player_id and bool(getattr(g, "glitch_key", None)) for g in games
    )
    return {
        SnapshotGoalKind.COMPLETED_PARTICIPATIONS: len(games),
        SnapshotGoalKind.COMPLETED_HOSTS: hosted,
        SnapshotGoalKind.EARLY_WINS: len(early),
        SnapshotGoalKind.GLITCH_WINS: glitch_wins,
        SnapshotGoalKind.COMPLETED_DAYS: len(days),
    }
