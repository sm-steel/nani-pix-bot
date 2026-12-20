from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nani_pix_bot.commands.achievements import newyear_gallery
from nani_pix_bot.jobs import newyear_achievement_posts
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.enums import (
    CurrencyReason,
    EventType,
    GameStatus,
    ItemSource,
    OutboxKind,
    PixelStage,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonResult, SeasonSchedule, SeasonXp
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.mechanics import OmikujiKind, OmikujiOutcome
from nani_pix_bot.services import events
from nani_pix_bot.services.achievements import newyear, newyear_games, outbox
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import refinish, state
from nani_pix_bot.services.seasons import dispatch, gift_envelopes, lifecycle, omikuji, season_shop

pytestmark = pytest.mark.achievements


@pytest.fixture
def newyear_season(session, fake_runs, monkeypatch):
    now = datetime.now(UTC)
    run = replace(fake_runs["demo_1"], run_id="newyear_1")
    fake_runs[run.run_id] = run
    monkeypatch.setattr(dispatch, "_handlers", {})
    newyear_games.register()
    season = SeasonSchedule(
        run_id=run.run_id,
        start_at=now - timedelta(days=1),
        end_at=now + timedelta(days=1),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add_all([season, Player(telegram_user_id=1), Player(telegram_user_id=2)])
    session.flush()
    return season


def test_core_completion_and_correction_pay_and_bundle(session, newyear_season):
    season = newyear_season
    inventory.grant(
        session, 2, inventory.ItemGrant("newyear_1/title.demo", ItemSource.ADMIN, season.id)
    )
    game = Game(
        starter_id=1,
        season_id=season.id,
        status=GameStatus.ACTIVE,
        glitch_key="dream_sequence",
        current_stage=PixelStage.STAGE_1,
        season_companions={"2": "newyear_1.companion.yuki"},
    )
    session.add(game)
    session.flush()
    session.add(GameGuess(game_id=game.id, player_id=2, stage=1, text="anime"))
    state.force_unsolved(game, cause="timeout")
    refinish(session, game, winner_id=2)
    win = session.scalars(select(EventLog).where(EventLog.event_type == EventType.GAME_WON)).one()
    involved = events.Involved(actor_id=2, subject_id=1, game_id=game.id)
    events.emit(session, EventType.GAME_WON, involved, **win.data)
    completion = session.get_one(SeasonGameCompletion, (season.id, game.id))
    assert completion.ordinal == 1
    for player in (1, 2):
        assert newyear.progress_for(session, season.id, player)["marathon_runner"] == 1
    held = {grant.key: grant.reward for grant in newyear.grants_for(session, season.id, 2)}
    assert held["newyear_1.color_theory"] == 75
    assert held["newyear_1.first_walk"] == 75
    assert held["newyear_1.opening_theme"] == 0
    assert held["newyear_1.winter_wardrobe"] == 0
    rows = outbox.pending_newyear_game(session, game.id)
    pending = [row for row in outbox.pending(session, 20) if row.kind == OutboxKind.NY27_UNLOCKS]
    assert [row.id for row in rows] == [row.id for row in pending]
    post = newyear_achievement_posts.render(session, rows[0], "ru")
    assert post.row_ids == tuple(row.id for row in rows)
    assert post.dm_payload == "ach_newyear"
    assert "Игроков: 2" in post.text
    for lang in ("en", "ru"):
        gallery, _ = newyear_gallery.view(session, 2, 1, lang)
        assert ("Color Theory" if lang == "en" else "Теория цвета") in gallery
        assert "75 💠" in gallery


def test_finalization_preserves_ordinary_payouts_in_one_digest(session, newyear_season):
    season = newyear_season
    season.status = SeasonStatus.CLOSING
    session.add_all(
        [SeasonXp(season_id=season.id, player_id=i, amount=50, source=XpSource.WIN) for i in (1, 2)]
    )
    lifecycle.advance(session, datetime.now(UTC))
    assert season.status == SeasonStatus.ENDED
    (digest,) = [row for row in outbox.pending(session, 20) if row.kind == OutboxKind.NY27_UNLOCKS]
    grants = session.scalars(
        select(AchievementGrant).where(
            AchievementGrant.id.in_(digest.payload["grant_ids"]),
            AchievementGrant.key == "season_podium_1",
        )
    )
    assert {(grant.player_id, grant.reward) for grant in grants} == {(1, 500), (2, 500)}
    assert len(list(session.scalars(select(SeasonResult)))) == 2


def test_manual_win_without_recorded_guess_awards_only_win_progress(session, newyear_season):
    season = newyear_season
    game = Game(
        starter_id=1,
        season_id=season.id,
        status=GameStatus.ACTIVE,
        glitch_key="dream_sequence",
        current_stage=PixelStage.STAGE_1,
    )
    session.add(game)
    session.flush()
    state.force_unsolved(game, cause="timeout")
    refinish(session, game, winner_id=2)
    assert session.get(SeasonGameParticipant, (season.id, game.id, 2)) is None
    progress = newyear.progress_for(session, season.id, 2)
    assert progress["wide_awake"] == 1
    assert progress.get("marathon_runner", 0) == 0
    assert any(
        grant.key == "newyear_1.color_theory" for grant in newyear.grants_for(session, season.id, 2)
    )


def test_original_gift_run_ships_after_close_without_standings_changes(session, newyear_season):
    season = newyear_season
    gift = gift_envelopes.issue(session, gift_envelopes.GiftSource(season.id, 1, "test", "1"))
    gift_envelopes.send(session, gift.id, 1, 2)
    assert {grant.key for grant in newyear.grants_for(session, season.id, 1)} == {
        "newyear_1.gift_exchange"
    }
    season.status = SeasonStatus.ENDED
    session.flush()
    for _ in range(2):
        gift_envelopes.open_envelope(session, gift.id, 2, lambda *_: {"prize": "souvenir"})
    assert [grant.key for grant in newyear.grants_for(session, season.id, 2)] == [
        "newyear_1.first_surprise"
    ]
    assert session.scalar(select(SeasonXp.id)) is None


def test_shop_purchase_bundles_final_balance_with_owned_cosmetic(session, newyear_season):
    season = newyear_season
    run = registry.get(season.run_id)
    assert run is not None
    player = session.get_one(Player, 1)
    inventory.grant(
        session, 1, inventory.ItemGrant("newyear_1/title.demo", ItemSource.ADMIN, season.id)
    )
    entry = wallet.LedgerEntry(CurrencyReason.SEASON_GOAL, season_id=season.id, coins=True)
    wallet.credit(session, player, 40, entry)
    season_shop.buy(session, season, run, player, 0)
    assert wallet.balance(session, 1, season.id) == 0
    [digest] = [row for row in outbox.pending(session, 20) if row.kind == OutboxKind.NY27_UNLOCKS]
    grants = session.scalars(
        select(AchievementGrant.key).where(AchievementGrant.id.in_(digest.payload["grant_ids"]))
    )
    assert {"newyear_1.winter_wardrobe", "newyear_1.last_mandarin"} <= set(grants)


def test_fortune_draw_records_its_own_local_date(session, newyear_season, fake_runs):
    run = fake_runs[newyear_season.run_id]
    fake_runs[run.run_id] = replace(run, omikuji=(OmikujiOutcome(OmikujiKind.DAIKICHI, 100),))
    player = session.get_one(Player, 1)
    omikuji.draw(session, player, datetime(2026, 12, 31, 23, 30, tzinfo=UTC))
    omikuji.draw(session, player, datetime(2027, 1, 1, 23, 30, tzinfo=UTC))
    progress = newyear.progress_for(session, newyear_season.id, 1)
    assert progress["fortune_seeker"] == 2
    assert progress["_great_blessing_days"] == 2
    assert "newyear_1.fortune_seeker" in {
        row.key for row in newyear.grants_for(session, newyear_season.id, 1)
    }
