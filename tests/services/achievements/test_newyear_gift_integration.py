from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nani_pix_bot.jobs import newyear_achievement_posts
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    CosmeticSlot,
    CurrencyReason,
    EventType,
    GameStatus,
    ItemSource,
    OutboxKind,
    SeasonStatus,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonResult, SeasonSchedule, SeasonXp
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.seasons.runs.newyear_1 import RUN
from nani_pix_bot.services import events, ny27_gift_store, ny27_reward_events
from nani_pix_bot.services.achievements import newyear, newyear_games, outbox
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import state
from nani_pix_bot.services.ny27_gifts import EXHAUSTED_COIN_AWARD, gift_items
from nani_pix_bot.services.ny27_social import companions
from nani_pix_bot.services.ny27_social.progress import on_season_event
from nani_pix_bot.services.rooms.catalogue import FURNITURE
from nani_pix_bot.services.rooms.integration import ROOMS
from nani_pix_bot.services.seasons import dispatch, lifecycle, progress, season_shop

pytestmark = pytest.mark.achievements
_NOW = datetime.now(UTC)
_FURNITURE = ("room_furniture.screen.projector", "room_furniture.table.kotatsu")


@pytest.fixture
def integrated_season(session, fake_runs, monkeypatch):
    album = tuple(
        Item(
            f"album_card.{i:02}",
            CosmeticSlot.ALBUM_CARD,
            f"album/{i:02}.webp",
            {"EN": f"Card {i}", "RU": f"Card {i}"},
        )
        for i in range(1, 37)
    )
    run = replace(RUN, items=(*RUN.items, *album))
    fake_runs[run.run_id] = run
    season = SeasonSchedule(
        run_id=run.run_id,
        start_at=_NOW - timedelta(days=1),
        end_at=_NOW + timedelta(days=1),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add_all([season, Player(telegram_user_id=1), Player(telegram_user_id=2)])
    session.flush()
    monkeypatch.setattr(dispatch, "_handlers", {})
    newyear_games.register()
    dispatch.register(run.run_id, ny27_reward_events.on_event)
    return season


def _play(session, season):
    game = Game(starter_id=1, season_id=season.id, status=GameStatus.ACTIVE)
    session.add(game)
    session.flush()
    session.add(GameGuess(game_id=game.id, player_id=2, stage=1, text="anime"))
    state.force_unsolved(game, cause="timeout")
    return game.id


def _keys(session, season, player_id):
    return {grant.key for grant in newyear.grants_for(session, season.id, player_id)}


def test_published_clue_counts_once_for_a_sharer_who_never_guessed(session, integrated_season):
    game = Game(starter_id=1, season_id=integrated_season.id, status=GameStatus.ACTIVE)
    session.add(game)
    session.flush()
    share = events.Involved(actor_id=2, game_id=game.id)
    events.emit(session, EventType.CLUE_SHARED, share, purchase_id=1)
    state.force_unsolved(game, cause="timeout")
    events.emit(session, EventType.CLUE_SHARED, share, purchase_id=2)
    progress = newyear.progress_for(session, integrated_season.id, 2)
    assert progress["helping_hand"] == progress["marathon_runner"] == 1
    assert _keys(session, integrated_season, 2) == {
        "newyear_1.helping_hand",
        "newyear_1.snack_break",
    }


def test_earned_gift_pays_only_once_and_achievements_use_original_run(session, integrated_season):
    season = integrated_season
    game_ids = [_play(session, season) for _ in range(3)]
    [gift] = ny27_gift_store.envelopes(session, 1)
    [other] = ny27_gift_store.envelopes(session, 2)
    sent = ny27_gift_store.send(session, gift.id, 1, ny27_gift_store.GiftTarget(2, True))
    assert sent == ny27_gift_store.GiftSent(2, changed=True)
    assert ny27_gift_store.send(session, gift.id, 1, ny27_gift_store.GiftTarget(2, True)) == (
        ny27_gift_store.GiftSent(2, changed=False)
    )
    for item in gift_items():
        inventory.grant(
            session, 2, inventory.ItemGrant(f"newyear_1/{item.key}", ItemSource.GIFT, season.id)
        )
    balance = wallet.balance(session, 2, season.id)
    result = ny27_gift_store.open_received(session, gift.id, 2, _NOW)
    assert isinstance(result, ny27_gift_store.GiftOpened)
    assert result.prize.key == "coins"
    assert ny27_gift_store.open_received(session, gift.id, 2, _NOW) == result
    assert wallet.balance(session, 2, season.id) == balance + EXHAUSTED_COIN_AWARD
    [transfer] = session.scalars(
        select(CurrencyTransfer).where(CurrencyTransfer.reason == CurrencyReason.SEASON_GIFT)
    ).all()
    assert transfer.season_id == season.id
    season.status = SeasonStatus.CLOSING
    lifecycle.advance(session, _NOW + timedelta(days=2))
    assert season.status == SeasonStatus.ENDED
    standings = select(SeasonResult.player_id, SeasonResult.rank, SeasonResult.xp).order_by(
        SeasonResult.player_id
    )
    frozen = session.execute(standings).all()
    frozen_xp = session.scalars(select(SeasonXp.id)).all()
    ny27_gift_store.send(session, other.id, 2, ny27_gift_store.GiftTarget(1, True))
    for item in gift_items():
        inventory.grant(
            session, 1, inventory.ItemGrant(f"newyear_1/{item.key}", ItemSource.GIFT, season.id)
        )
    opened = ny27_gift_store.open_received(session, other.id, 1, _NOW)
    assert isinstance(opened, ny27_gift_store.GiftOpened)
    assert opened.prize.key == "ornament"
    assert session.scalars(select(SeasonXp.id)).all() == frozen_xp
    assert session.execute(standings).all() == frozen
    for player_id in (1, 2):
        assert {
            "newyear_1.gift_exchange",
            "newyear_1.first_surprise",
            "newyear_1.return_to_sender",
        } <= (_keys(session, season, player_id))
    rows = outbox.pending_newyear_game(session, game_ids[2])
    digest = newyear_achievement_posts.render(session, rows[0], "en")
    assert digest.row_ids == tuple(row.id for row in rows)
    assert "Players: 2" in digest.text


def test_owned_album_and_saved_room_share_live_achievement_progress(session, integrated_season):
    season = integrated_season
    other = SeasonSchedule(
        run_id="demo_1",
        start_at=_NOW - timedelta(days=3),
        end_at=_NOW - timedelta(days=2),
        status=SeasonStatus.ENDED,
        created_by=1,
    )
    session.add(other)
    session.flush()
    inventory.grant(
        session, 1, inventory.ItemGrant("newyear_1/album_card.08", ItemSource.ALBUM, other.id)
    )
    for number in range(1, 8):
        inventory.grant(
            session,
            1,
            inventory.ItemGrant(f"newyear_1/album_card.{number:02}", ItemSource.ALBUM, season.id),
        )
    initial = _keys(session, season, 1)
    assert newyear.progress_for(session, season.id, 1)["animation_collector"] == 7
    assert {
        "newyear_1.animation_collector",
        "newyear_1.series_complete",
        "newyear_1.first_print",
    } <= initial
    assert "newyear_1.double_feature" not in initial
    for number in (1, 2):
        item = inventory.ItemGrant(f"newyear_1/album_card.{number:02}", ItemSource.ALBUM, season.id)
        inventory.grant(session, 2, item)
    progress.save_progress(
        session,
        2,
        "room",
        "personal",
        {
            "revision": 1,
            "starter_items": [],
            "placements": {
                "poster_1": "newyear_1/album_card.01",
                "poster_2": "newyear_1/album_card.02",
            },
        },
    )
    assert "newyear_1.double_feature" not in _keys(session, season, 2)
    starter = "newyear_1/room_furniture.wallpaper.cream"
    room = {"revision": 0, "starter_items": [starter], "placements": {"wallpaper": starter}}
    progress.save_progress(session, 1, "room", "personal", room)
    assert _keys(session, season, 1) == initial
    selections = [
        (i, offer.price) for i, offer in enumerate(RUN.shop) if offer.item_key in _FURNITURE
    ]
    assert len(selections) == 2
    player = session.get_one(Player, 1)
    coins = wallet.LedgerEntry(CurrencyReason.SEASON_GOAL, season_id=season.id, coins=True)
    wallet.credit(session, player, 1 + sum(price for _, price in selections), coins)
    for index, _ in selections:
        season_shop.buy(session, season, RUN, player, season_shop.Selection(index, 0))
    assert wallet.balance(session, 1, season.id) == 1
    placements = {
        "screen": "newyear_1/room_furniture.screen.projector",
        "table": "newyear_1/room_furniture.table.kotatsu",
        "poster_1": "newyear_1/album_card.01",
        "poster_2": "newyear_1/album_card.07",
    }
    layout = {**room, "revision": 1, "placements": placements}
    for _ in range(2):
        progress.save_progress(session, 1, "room", "personal", layout)
    newly_earned = _keys(session, season, 1) - initial
    assert newly_earned == {
        "newyear_1.double_feature",
        "newyear_1.housewarming",
        "newyear_1.home_cinema",
        "newyear_1.interior_designer",
    }
    digests = [row for row in outbox.pending(session, 50) if row.kind == OutboxKind.NY27_UNLOCKS]
    awards = session.scalars(
        select(AchievementGrant).where(AchievementGrant.id.in_(digests[-1].payload["grant_ids"]))
    )
    grants = {grant.key: grant for grant in awards}
    assert {key: grant.reward for key, grant in grants.items()} == {
        key: 75 if key == "newyear_1.housewarming" else 0 for key in newly_earned
    }
    transfer_id = grants["newyear_1.housewarming"].transfer_id
    assert transfer_id is not None
    transfer = session.get_one(CurrencyTransfer, transfer_id)
    assert (transfer.amount, transfer.to_player_id) == (75, 1)


def test_real_room_with_shop_catalogue_and_pet_earns_gold_furniture_tiers(
    session, integrated_season
):
    season = integrated_season
    season.started_at = season.start_at
    dispatch.register(season.run_id, on_season_event)
    _play(session, season)
    assert companions.equip(session, 1, "mochi")
    shop = [
        (index, offer.price, f"newyear_1/{offer.item_key}")
        for index, offer in enumerate(RUN.shop)
        if offer.item_key.startswith("room_furniture.")
    ]
    assert len(shop) == 12
    player = session.get_one(Player, 1)
    coins = wallet.LedgerEntry(CurrencyReason.SEASON_GOAL, season_id=season.id, coins=True)
    opening_balance = wallet.balance(session, 1, season.id)
    wallet.credit(session, player, sum(price for _, price, _ in shop), coins)
    for index, _, _ in shop[:-1]:
        season_shop.buy(session, season, RUN, player, season_shop.Selection(index, 0))
    assert "newyear_1.club_patron" not in _keys(session, season, 1)
    season_shop.buy(session, season, RUN, player, season_shop.Selection(shop[-1][0], 0))
    assert wallet.balance(session, 1, season.id) == opening_balance
    room = ROOMS.view(session, 1, "en", initialize=True).room
    layout = {**room.layout, **{FURNITURE[item].slot: item for _, _, item in shop}}
    assert ROOMS.save(session, 1, room, layout)
    grants = newyear.grants_for(session, season.id, 1)
    assert sorted(grant.tier for grant in grants if grant.key == "newyear_1.interior_designer") == [
        1,
        2,
        3,
    ]
    assert {grant.key for grant in grants} >= {"newyear_1.home_cinema", "newyear_1.bedtime"}
    patron = next(grant for grant in grants if grant.key == "newyear_1.club_patron")
    assert patron.transfer_id is not None
    assert session.get_one(CurrencyTransfer, patron.transfer_id).amount == 200
