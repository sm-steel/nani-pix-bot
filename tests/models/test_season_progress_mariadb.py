"""Opt-in migration and locking tests against an empty disposable MariaDB schema."""

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, insert, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import EventType, GameStatus, ItemSource, PixelStage, SeasonStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonBalance, SeasonResult, SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.content import RunContent
from nani_pix_bot.seasons.runs.newyear_1 import RUN as NEWYEAR_RUN
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.game import state
from nani_pix_bot.services.seasons import finale, lifecycle
from tests.seasons_fixtures import NOW

_PREVIOUS = "f2c7a9d4e1b8"


@pytest.fixture
def mariadb(monkeypatch):
    raw_url = os.getenv("NY27_TEST_MARIADB_URL")
    if not raw_url:
        pytest.skip("set NY27_TEST_MARIADB_URL to an empty disposable database")
    url = make_url(raw_url)
    assert url.database == "ny27_test"
    assert url.host == "127.0.0.1"
    monkeypatch.setenv("DATABASE_URL", raw_url)
    engine = create_engine(url)
    assert inspect(engine).get_table_names() == []
    try:
        yield engine, Config("alembic.ini")
    finally:
        engine.dispose()


def _seed_legacy_game(engine):
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO players (telegram_user_id, wins, currency) VALUES (9, 0, 0)")
        )
        conn.execute(
            text(
                "INSERT INTO games (id, starter_id, status, wrong_guess_count, created_at) "
                "VALUES (9, 9, 'SETUP', 0, UTC_TIMESTAMP())"
            )
        )


def test_migration_and_concurrent_completion_on_mariadb(mariadb, fake_runs):
    engine, cfg = mariadb
    command.upgrade(cfg, "head")
    assert "season_game_completions" in inspect(engine).get_table_names()
    command.downgrade(cfg, _PREVIOUS)
    _seed_legacy_game(engine)
    command.upgrade(cfg, "head")
    run = fake_runs["demo_1"]
    fake_runs[run.run_id] = replace(run, content=RunContent(()))

    with Session(engine) as session, session.begin():
        legacy = session.get(Game, 9)
        assert legacy is not None
        assert (legacy.glitch_key, legacy.glitch_seed, legacy.season_companions) == (
            None,
            None,
            None,
        )
        season = SeasonSchedule(
            run_id=run.run_id,
            start_at=NOW,
            end_at=NOW,
            status=SeasonStatus.CLOSING,
            created_by=9,
        )
        session.add_all([season, Player(telegram_user_id=1), Player(telegram_user_id=2)])
        session.flush()
        season_id = season.id
        for game_id, starter in ((10, 1), (11, 2), (12, 1)):
            session.add(
                Game(
                    id=game_id,
                    starter_id=starter,
                    season_id=season_id,
                    status=GameStatus.ACTIVE,
                    current_stage=PixelStage.STAGE_1,
                )
            )

    def finish(session, game_id):
        state.force_unsolved(session.get(Game, game_id), cause="timeout")

    _concurrent(engine, finish, (10, 11, 12))

    def grant(session, _):
        return inventory.grant(
            session,
            1,
            inventory.ItemGrant(
                "demo_1/name_flair.blossom",
                ItemSource.STORY,
                season_id,
            ),
        )

    assert sorted(_concurrent(engine, grant, (1, 2))) == [False, True]
    _check_completion_constraints(engine, season_id)
    fake_runs[NEWYEAR_RUN.run_id] = NEWYEAR_RUN
    registry.all_items.cache_clear()
    _check_newyear_closing(engine)
    command.downgrade(cfg, _PREVIOUS)
    assert "season_game_completions" not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT starter_id FROM games WHERE id = 9")) == 9


def _check_newyear_closing(engine):
    host_id, winner_id = 21, 22
    with Session(engine) as session, session.begin():
        season = SeasonSchedule(
            run_id=NEWYEAR_RUN.run_id,
            start_at=NOW,
            end_at=NOW,
            status=SeasonStatus.CLOSING,
            created_by=host_id,
        )
        session.add_all(
            [season, Player(telegram_user_id=host_id), Player(telegram_user_id=winner_id)]
        )
        session.flush()
        season_id = season.id
        game = Game(
            starter_id=host_id,
            season_id=season_id,
            status=GameStatus.ACTIVE,
            current_stage=PixelStage.STAGE_1,
            title_english="Clannad",
        )
        session.add(game)
        session.flush()
        assert lifecycle.advance(session, NOW) == []
        state.record_guess(session, game, guesser_id=winner_id, guess_text="Clannad")

    with Session(engine) as session:
        archived = finale.archived_season(session)
        assert archived is not None
        assert archived.id == season_id
        for owner, expected in ((host_id, (1, 1, 0)), (winner_id, (1, 0, 1))):
            snapshot = finale.snapshot_for_player(session, season_id, owner)
            assert snapshot is not None
            counts = tuple(snapshot[key] for key in ("played", "hosted", "won"))
            assert counts == expected
            assert all(type(count) is int for count in counts)


def _concurrent(engine, operation, keys):
    ready = Barrier(len(keys), timeout=10)

    def run(key):
        with Session(engine) as session, session.begin():
            ready.wait()
            return operation(session, key)

    with ThreadPoolExecutor(max_workers=len(keys)) as executor:
        return list(executor.map(run, keys))


def _check_completion_constraints(engine, season_id):
    db = inspect(engine)
    participant_indices = db.get_indexes("season_game_participants")
    gift_indices = db.get_indexes("season_gifts")
    assert any(index["column_names"] == ["player_id", "season_id"] for index in participant_indices)
    assert any(index["column_names"] == ["recipient_id", "opened_at"] for index in gift_indices)
    with Session(engine) as session, session.begin():
        ordinals = select(SeasonGameCompletion.ordinal).order_by(SeasonGameCompletion.ordinal)
        assert list(session.scalars(ordinals)) == [1, 2, 3]
        assert len(list(session.scalars(select(SeasonGameParticipant)))) == 3
        season = session.get(SeasonSchedule, season_id)
        assert season is not None
        assert season.status == SeasonStatus.ENDED
        assert list(
            session.scalars(select(SeasonResult.player_id).order_by(SeasonResult.player_id))
        ) == [1, 2]
        assert list(session.scalars(select(SeasonBalance.coins))) == [0, 0]
        gained = select(EventLog).where(EventLog.event_type == EventType.ITEM_GAINED)
        assert len(list(session.scalars(gained))) == 1
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(
                insert(SeasonGameCompletion).values(
                    season_id=season_id, game_id=9, ordinal=1, completed_at=NOW
                )
            )
        session.delete(session.get(Game, 10))
        session.flush()
        assert session.get(SeasonGameCompletion, (season_id, 10)) is None
        assert session.get(SeasonGameParticipant, (season_id, 10, 1)) is None
