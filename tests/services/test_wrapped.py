from datetime import UTC, datetime

from sqlalchemy import func, select

from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    Currency,
    CurrencyParty,
    CurrencyReason,
    GameStatus,
    PixelStage,
    Rarity,
    SeasonStatus,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.wrapped import load_wrapped

START = datetime(2025, 12, 31, 21, tzinfo=UTC)
END = datetime(2026, 12, 31, 21, tzinfo=UTC)
AFTER = datetime(2027, 1, 3, tzinfo=UTC)
FEB = datetime(2026, 1, 31, 21, tzinfo=UTC)


def test_empty_history_marks_partial_coverage_and_year_in_progress(session):
    recap = load_wrapped(session, 7, now=FEB)
    assert recap.partial
    assert recap.in_progress
    assert recap.played == recap.hosted == recap.won == recap.achievements == 0
    assert recap.anime is recap.earliest_stage is recap.busiest_month is None
    assert recap.seasons == ()


def test_paid_activity_counts_once_and_payouts_are_not_actions(session):
    session.add(Game(id=1, starter_id=8, status=GameStatus.UNSOLVED, ended_at=START))
    session.flush()
    for reason in (CurrencyReason.BOUNTY, CurrencyReason.SHARPEN):
        session.add(
            CurrencyTransfer(
                from_type=CurrencyParty.PLAYER,
                from_player_id=7,
                to_type=CurrencyParty.HOUSE,
                reason=reason,
                amount=10,
                game_id=1,
            )
        )
    session.add(
        CurrencyTransfer(
            from_type=CurrencyParty.HOUSE,
            to_type=CurrencyParty.PLAYER,
            to_player_id=9,
            reason=CurrencyReason.COMPENSATION,
            amount=10,
            game_id=1,
        )
    )
    session.flush()
    assert load_wrapped(session, 7, now=FEB).played == 1
    assert load_wrapped(session, 9, now=FEB).played == 0


def test_distinct_participation_ties_and_moscow_completion_dates(session):
    session.add(
        SeasonSchedule(
            id=10,
            run_id="sakura_1",
            start_at=START,
            end_at=END,
            status=SeasonStatus.ENDED,
            created_by=7,
        )
    )
    session.add_all(
        [
            Game(
                id=1,
                starter_id=7,
                status=GameStatus.UNSOLVED,
                ended_at=START,
                title_english="Old title",
                anilist_id=81,
                season_id=10,
            ),
            Game(
                id=2,
                starter_id=8,
                status=GameStatus.WON,
                winner_id=7,
                ended_at=START,
                title_english="Other show",
                current_stage=PixelStage.STAGE_3,
            ),
            Game(
                id=3,
                starter_id=99,
                status=GameStatus.WON,
                winner_id=7,
                ended_at=FEB.replace(second=1),
                title_english="New title",
                title_russian="Новое название",
                anilist_id=81,
                hard_mode=True,
                hard_mode_turn=1,
                season_id=10,
            ),
            Game(
                id=4,
                starter_id=8,
                status=GameStatus.WON,
                winner_id=7,
                ended_at=FEB,
                title_english="Other show",
                current_stage=PixelStage.STAGE_2,
                total_guess_count=2,
            ),
            Game(id=5, starter_id=7, status=GameStatus.ACTIVE, created_at=FEB),
            Game(
                id=6,
                starter_id=7,
                status=GameStatus.WON,
                winner_id=7,
                ended_at=END,
                current_stage=PixelStage.STAGE_1,
            ),
            Game(
                id=7,
                starter_id=7,
                status=GameStatus.UNSOLVED,
                ended_at=datetime(2025, 12, 31, 20, 59, tzinfo=UTC),
            ),
            Game(id=8, starter_id=7, status=GameStatus.UNSOLVED, ended_at=FEB, boss_game=True),
        ]
    )
    session.add_all(
        GameGuess(game_id=4, player_id=7, text="guess", stage=2, created_at=FEB) for _ in range(2)
    )
    recap = load_wrapped(session, 7, now=AFTER)
    fixture_wins = session.scalar(
        select(func.count())
        .select_from(Game)
        .where(Game.winner_id == 7, Game.ended_at >= START, Game.ended_at < END)
    )
    assert (recap.played, recap.hosted, recap.won) == (4, 1, fixture_wins)
    assert recap.earliest_stage == 2
    assert recap.earliest_turn == 1
    assert recap.anime is not None
    assert (recap.anime.games, recap.anime.tied, recap.anime.title("ru")) == (
        2,
        2,
        "Новое название",
    )
    assert recap.busiest_month is not None
    assert (recap.busiest_month.month, recap.busiest_month.games, recap.busiest_month.tied) == (
        1,
        2,
        2,
    )
    assert [(row.run_id, row.played, row.won) for row in recap.seasons] == [("sakura_1", 2, 1)]
    assert not recap.in_progress
    assert not recap.partial


def test_guess_only_games_merge_provider_aliases_and_exclude_the_bot_host(session):
    session.add_all(
        [
            Game(
                id=1,
                starter_id=8,
                status=GameStatus.UNSOLVED,
                ended_at=START,
                anilist_id=37,
                title_english="First name",
                total_guess_count=2,
            ),
            Game(
                id=2,
                starter_id=8,
                status=GameStatus.UNSOLVED,
                ended_at=FEB,
                anilist_id=37,
                shikimori_id=64,
                title_english="Another name",
                total_guess_count=1,
            ),
            Game(
                id=3,
                starter_id=8,
                status=GameStatus.UNSOLVED,
                ended_at=FEB,
                shikimori_id=64,
                title_english="Latest name",
                total_guess_count=1,
            ),
            Game(
                id=4,
                starter_id=7,
                status=GameStatus.UNSOLVED,
                ended_at=FEB,
                boss_game=True,
                total_guess_count=1,
            ),
        ]
    )
    session.add_all(
        GameGuess(game_id=game_id, player_id=7, text="guess", stage=1)
        for game_id in (1, 1, 2, 3, 4)
    )
    recap = load_wrapped(session, 7, now=AFTER)
    assert (recap.played, recap.hosted, recap.won) == (3, 0, 0)
    assert recap.anime is not None
    assert (recap.anime.games, recap.anime.tied, recap.anime.title("en")) == (3, 1, "Latest name")


def test_legacy_game_history_is_counted_with_partial_coverage(session):
    session.add(Game(starter_id=7, status=GameStatus.UNSOLVED, created_at=FEB))
    recap = load_wrapped(session, 7, now=AFTER)
    assert recap.played == recap.hosted == 1
    assert recap.partial
    assert recap.coverage_start == FEB


def _transfer(row_id, amount, *, incoming=True, at=START, reverse=None, coins=False):
    return CurrencyTransfer(
        id=row_id,
        amount=amount,
        created_at=at,
        reverses_id=reverse,
        from_type=CurrencyParty.HOUSE if incoming else CurrencyParty.PLAYER,
        from_player_id=None if incoming else 7,
        to_type=CurrencyParty.PLAYER if incoming else CurrencyParty.HOUSE,
        to_player_id=7 if incoming else None,
        currency=Currency.SEASON if coins else Currency.BASE,
        season_id=1 if coins else None,
        reason=CurrencyReason.REFUND if reverse else CurrencyReason.TIP,
    )


def test_pixels_use_ledger_and_ignore_refunded_rows_across_years(session):
    session.add_all(
        [
            _transfer(1, 30),
            _transfer(2, 12, incoming=False),
            _transfer(3, 10, incoming=False),
            _transfer(4, 10, reverse=3, at=END),
            _transfer(5, 50, coins=True),
            _transfer(6, 25, at=END),
            _transfer(7, 8, incoming=False),
            _transfer(8, 8, reverse=7, at=AFTER),
        ]
    )
    session.add_all(
        AchievementGrant(
            player_id=player,
            key="test",
            tier=tier,
            rarity=Rarity.BRONZE,
            reward=0,
            points=1,
            granted_at=at,
        )
        for player, tier, at in [(7, 1, START), (7, 2, END), (8, 1, START)]
    )
    recap = load_wrapped(session, 7, now=END)
    assert (recap.earned, recap.spent, recap.achievements) == (30, 20, 1)
    assert load_wrapped(session, 7, now=AFTER).spent == 12
