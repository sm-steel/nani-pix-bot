"""Read a player's annual recap from retained game and economy records."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import Currency, GameStatus
from nani_pix_bot.models.game import Game, bot_hosted_clause
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.economy.wallet import REVERSAL_REASONS
from nani_pix_bot.services.events import as_utc
from nani_pix_bot.services.game.state import display_title
from nani_pix_bot.services.game.win_facts import stage_number
from nani_pix_bot.services.wrapped_anime import favorite_games

YEAR = 2026
MOSCOW = ZoneInfo("Europe/Moscow")
START = datetime(YEAR, 1, 1, tzinfo=MOSCOW).astimezone(UTC)
END = datetime(YEAR + 1, 1, 1, tzinfo=MOSCOW).astimezone(UTC)
_FINISHED = (GameStatus.WON, GameStatus.UNSOLVED)
_completed_at = func.coalesce(Game.ended_at, Game.created_at)


@dataclass(frozen=True)
class FavoriteAnime:
    """The most played title and the number of anime sharing its count."""

    en: str
    ru: str
    games: int
    tied: int

    def title(self, lang: str) -> str:
        """Return the title in the group's language."""
        return self.ru if lang == "ru" else self.en


@dataclass(frozen=True)
class BusiestMonth:
    """The first peak month and the number of months sharing the peak."""

    month: int
    games: int
    tied: int


@dataclass(frozen=True)
class SeasonHighlight:
    """The player's participation and wins in one tagged season."""

    run_id: str
    played: int
    won: int


@dataclass(frozen=True)
class Wrapped:
    """A private 2026 recap for one player."""

    played: int
    hosted: int
    won: int
    anime: FavoriteAnime | None
    earliest_stage: int | None
    earliest_turn: int | None
    busiest_month: BusiestMonth | None
    achievements: int
    earned: int
    spent: int
    seasons: tuple[SeasonHighlight, ...]
    coverage_start: datetime | None
    partial: bool
    in_progress: bool


def _games(session: Session, player_id: int, cutoff: datetime) -> list[Game]:
    guessed = (
        select(GameGuess.id)
        .where(GameGuess.game_id == Game.id, GameGuess.player_id == player_id)
        .exists()
    )
    hosted = (Game.starter_id == player_id) & ~bot_hosted_clause()
    return list(
        session.scalars(
            select(Game)
            .where(
                Game.status.in_(_FINISHED),
                _completed_at >= START,
                _completed_at < cutoff,
                ~((Game.starter_id == player_id) & bot_hosted_clause()),
                or_(hosted, Game.winner_id == player_id, guessed),
            )
            .order_by(_completed_at, Game.id)
        )
    )


def _pixels(session: Session, player_id: int, cutoff: datetime, now: datetime) -> tuple[int, int]:
    transfer = CurrencyTransfer
    reversal = aliased(CurrencyTransfer)
    reversed_row = (
        select(reversal.id)
        .where(reversal.reverses_id == transfer.id, reversal.created_at <= now)
        .exists()
    )
    rows = session.execute(
        select(transfer.to_player_id, transfer.from_player_id, func.sum(transfer.amount))
        .where(
            transfer.currency == Currency.BASE,
            transfer.created_at >= START,
            transfer.created_at < cutoff,
            transfer.reverses_id.is_(None),
            transfer.reason.not_in(REVERSAL_REASONS),
            ~reversed_row,
            or_(transfer.to_player_id == player_id, transfer.from_player_id == player_id),
        )
        .group_by(transfer.to_player_id, transfer.from_player_id)
    )
    earned = spent = 0
    for recipient, sender, amount in rows:
        earned += amount if recipient == player_id else 0
        spent += amount if sender == player_id else 0
    return earned, spent


def _achievements(session: Session, player_id: int, cutoff: datetime) -> int:
    grant = AchievementGrant
    return (
        session.scalar(
            select(func.count())
            .select_from(grant)
            .where(
                grant.player_id == player_id, grant.granted_at >= START, grant.granted_at < cutoff
            )
        )
        or 0
    )


def _coverage(session: Session, cutoff: datetime) -> tuple[datetime | None, bool]:
    first = session.scalar(
        select(func.min(_completed_at)).where(Game.status.in_(_FINISHED), _completed_at < cutoff)
    )
    first = as_utc(first) if first is not None else None
    if first is None or first > START:
        return first, True
    guess_count = (
        select(func.count(GameGuess.id)).where(GameGuess.game_id == Game.id).scalar_subquery()
    )
    gaps = select(Game.id).where(
        Game.status.in_(_FINISHED),
        _completed_at >= START,
        _completed_at < cutoff,
        or_(Game.ended_at.is_(None), Game.total_guess_count > guess_count),
    )
    return START, bool(session.scalar(select(gaps.exists())))


def _busiest_month(games: list[Game]) -> BusiestMonth | None:
    counts = Counter(
        as_utc(game.ended_at or game.created_at).astimezone(MOSCOW).month for game in games
    )
    if not counts:
        return None
    peak = max(counts.values())
    leaders = [month for month, count in counts.items() if count == peak]
    return BusiestMonth(min(leaders), peak, len(leaders))


def _seasons(session: Session, games: list[Game], wins: list[Game]) -> tuple[SeasonHighlight, ...]:
    played = Counter(game.season_id for game in games if game.season_id is not None)
    won = Counter(game.season_id for game in wins)
    if not played:
        return ()
    rows = session.execute(
        select(SeasonSchedule.id, SeasonSchedule.run_id)
        .where(SeasonSchedule.id.in_(played))
        .order_by(SeasonSchedule.start_at.desc(), SeasonSchedule.id.desc())
    )
    return tuple(SeasonHighlight(run, played[season], won[season]) for season, run in rows)


def _earliest(wins: list[Game], *, hard_mode: bool) -> int | None:
    return min(
        (stage for game in wins if game.hard_mode == hard_mode and (stage := stage_number(game))),
        default=None,
    )


def load_wrapped(session: Session, player_id: int, *, now: datetime) -> Wrapped:
    """Load completed games by Moscow result date and earnings by ledger date."""
    now = as_utc(now)
    cutoff = min(END, now)
    games = _games(session, player_id, cutoff)
    wins = [game for game in games if game.status == GameStatus.WON and game.winner_id == player_id]
    favorite = favorite_games(games)
    anime = None
    if favorite is not None:
        game, count, tied = favorite
        anime = FavoriteAnime(display_title(game, "en"), display_title(game, "ru"), count, tied)
    coverage_start, partial = _coverage(session, cutoff)
    earned, spent = _pixels(session, player_id, cutoff, now)
    return Wrapped(
        played=len(games),
        hosted=sum(game.starter_id == player_id and not game.bot_hosted for game in games),
        won=len(wins),
        anime=anime,
        earliest_stage=_earliest(wins, hard_mode=False),
        earliest_turn=_earliest(wins, hard_mode=True),
        busiest_month=_busiest_month(games),
        achievements=_achievements(session, player_id, cutoff),
        earned=earned,
        spent=spent,
        seasons=_seasons(session, games, wins),
        coverage_start=coverage_start,
        partial=partial,
        in_progress=now < END,
    )
