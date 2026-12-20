from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from nani_pix_bot.models.base import Base
from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import EventType, GameStatus, ItemSource, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import events
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.ny27_cabinet import (
    BondMilestone,
    DisplayChoice,
    TrophySlot,
    award_bond,
    cabinet,
    displayed,
    set_display,
)
from nani_pix_bot.services.ny27_gift_store import (
    GiftOpened,
    GiftRefusal,
    GiftSent,
    GiftTarget,
    earn,
    envelopes,
    open_received,
    recipients,
    send,
)
from nani_pix_bot.services.ny27_gifts import GIFT_REWARDS, gift_items
from nani_pix_bot.services.ny27_reward_events import on_close, on_event
from nani_pix_bot.services.ny27_trophies import BOND_TROPHIES, trophy_items
from nani_pix_bot.services.seasons import conversion, dispatch, progress
from nani_pix_bot.services.seasons.dispatch import SeasonEvent

NOW = datetime(2026, 12, 31, 16, tzinfo=UTC)
HOST, GUEST, OTHER, OUTSIDER = 101, 202, 303, 404


def _new_marathon(session):
    era = SeasonSchedule(
        run_id="newyear_1",
        start_at=NOW - timedelta(days=5),
        end_at=NOW + timedelta(days=10),
        status=SeasonStatus.ACTIVE,
        created_by=HOST,
    )
    session.add_all([era, *(Player(telegram_user_id=p) for p in (HOST, GUEST, OTHER, OUTSIDER))])
    session.flush()
    return era


@pytest.fixture
def marathon(session, fake_runs, monkeypatch):
    era = _new_marathon(session)
    template = fake_runs["demo_1"]
    items = {
        f"newyear_1/{item.key}": registry.ResolvedItem(f"newyear_1/{item.key}", template, item)
        for item in gift_items()
    }
    monkeypatch.setattr(registry, "item", items.get)
    return era


def _play(session, season, ordinal, participants=(HOST, GUEST, OTHER)):
    game = Game(starter_id=HOST, season_id=season.id, status=GameStatus.UNSOLVED)
    session.add(game)
    session.flush()
    completion = SeasonGameCompletion(
        season_id=season.id,
        game_id=game.id,
        ordinal=ordinal,
        completed_at=NOW,
    )
    session.add(completion)
    session.flush()
    session.add_all(
        [
            SeasonGameParticipant(
                season_id=season.id, game_id=game.id, player_id=pid, hosted=pid == HOST
            )
            for pid in participants
        ]
    )
    session.flush()
    event = LoggedEvent(ordinal, EventType.GAME_UNSOLVED, None, HOST, game.id, {}, NOW)
    return SeasonEvent(season, game, event, completion, participants, first_completion=True)


def _earned_gift(session, season):
    for ordinal in range(1, 4):
        on_event(session, _play(session, season, ordinal))
    earn(session, season.id, HOST)
    assert len(envelopes(session, HOST)) == 1
    return envelopes(session, HOST)[0].id


def _exhaust(session, season, player_id):
    session.add_all(
        [
            OwnedItem(
                player_id=player_id,
                item_id=reward.item_id,
                source=ItemSource.GIFT,
                season_id=season.id,
            )
            for reward in GIFT_REWARDS
        ]
    )
    session.flush()


def test_send_keeps_original_recipient_and_inbox_after_close(session, marathon):
    gift_id = _earned_gift(session, marathon)
    marathon.status = SeasonStatus.ENDED
    assert recipients(session, marathon.id, HOST) == [GUEST, OTHER]
    assert send(session, gift_id, OTHER, GiftTarget(GUEST, True)) == GiftRefusal.UNAVAILABLE
    assert send(session, gift_id, HOST, GiftTarget(OUTSIDER, True)) == GiftRefusal.RECIPIENT
    assert send(session, gift_id, HOST, GiftTarget(GUEST, False)) == GiftRefusal.RECIPIENT
    assert send(session, gift_id, HOST, GiftTarget(HOST, True)) == GiftRefusal.RECIPIENT
    sent = send(session, gift_id, HOST, GiftTarget(GUEST, True))
    assert isinstance(sent, GiftSent)
    assert sent.changed
    retried = send(session, gift_id, HOST, GiftTarget(OTHER, True))
    assert isinstance(retried, GiftSent)
    assert retried.recipient_id == GUEST
    assert not retried.changed
    assert gift_id in {gift.id for gift in envelopes(session, GUEST)}
    assert gift_id not in {gift.id for gift in envelopes(session, OTHER)}


def test_dispatch_counts_distinct_participants_and_earns_on_third_completion(
    session, marathon, monkeypatch
):
    monkeypatch.setattr(dispatch, "_handlers", {})
    dispatch.register(marathon.run_id, on_event)
    for ordinal in range(1, 4):
        game = Game(starter_id=HOST, season_id=marathon.id, status=GameStatus.UNSOLVED)
        session.add(game)
        session.flush()
        session.add_all(
            [
                GameGuess(game_id=game.id, player_id=GUEST, text=guess, stage=1, correct=False)
                for guess in ("first", "second")
            ]
        )
        event = LoggedEvent(ordinal, EventType.GAME_UNSOLVED, None, HOST, game.id, {}, NOW)
        assert dispatch.on_event(session, event) is dispatch.DispatchResult.TRANSACTIONAL
        assert dispatch.on_event(session, event) is dispatch.DispatchResult.DUPLICATE
        assert len(envelopes(session, GUEST)) == (ordinal == 3)
    assert len(envelopes(session, HOST)) == 1
    assert not envelopes(session, OTHER)


def test_concurrent_sends_bind_exactly_once(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'race.db').as_posix()}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session, session.begin():
            gift_id = _earned_gift(session, _new_marathon(session))
        barrier = Barrier(2, timeout=10)

        def attempt(recipient_id):
            with Session(engine) as session, session.begin():
                barrier.wait()
                # SQLite needs a write transaction where MariaDB takes row locks.
                session.execute(text("BEGIN IMMEDIATE"))
                return send(session, gift_id, HOST, GiftTarget(recipient_id, True))

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(attempt, (GUEST, OTHER)))
        deliveries = [result for result in results if isinstance(result, GiftSent)]
        assert len(deliveries) == 2
        first, retry = sorted(deliveries, key=lambda result: not result.changed)
        assert first.changed
        assert not retry.changed
        assert first.recipient_id == retry.recipient_id
        with Session(engine) as session:
            assert gift_id in {gift.id for gift in envelopes(session, first.recipient_id)}
    finally:
        engine.dispose()


def test_open_replays_saved_collectible_and_checks_owner(session, marathon):
    gift_id = _earned_gift(session, marathon)
    send(session, gift_id, HOST, GiftTarget(GUEST, True))
    assert open_received(session, gift_id, HOST, NOW) == GiftRefusal.UNAVAILABLE
    first = open_received(session, gift_id, GUEST, NOW)
    assert open_received(session, gift_id, GUEST, NOW + timedelta(days=30)) == first
    assert session.scalar(select(func.count()).select_from(OwnedItem)) == 1


def test_exhausted_active_prize_rolls_back_and_pays_once(session, marathon, fake_runs):
    gift_id = _earned_gift(session, marathon)
    send(session, gift_id, HOST, GiftTarget(GUEST, True))
    _exhaust(session, marathon, GUEST)
    session.commit()
    pending = open_received(session, gift_id, GUEST, NOW)
    assert isinstance(pending, GiftOpened)
    assert pending.prize.key == "coins"
    session.rollback()
    assert wallet.balance(session, GUEST, marathon.id) == 0
    reward = open_received(session, gift_id, GUEST, NOW)
    assert reward == open_received(session, gift_id, GUEST, NOW)
    assert wallet.balance(session, GUEST, marathon.id) == 30
    assert session.scalar(select(func.count()).select_from(CurrencyTransfer)) == 1
    marathon.status = SeasonStatus.ENDED
    run = fake_runs["demo_1"]
    converted = conversion.convert(session, marathon, run)
    assert converted.coins == 30
    assert converted.currency == 30 // run.coins_per_currency
    assert open_received(session, gift_id, GUEST, NOW + timedelta(days=30)) == reward
    assert wallet.balance(session, GUEST, marathon.id) == 0
    assert wallet.balance(session, GUEST) == converted.currency


@pytest.mark.parametrize("status", [SeasonStatus.CLOSING, SeasonStatus.ENDED, SeasonStatus.ACTIVE])
def test_exhausted_post_window_prize_has_stable_number(session, marathon, status):
    gift_id = _earned_gift(session, marathon)
    send(session, gift_id, HOST, GiftTarget(GUEST, True))
    _exhaust(session, marathon, GUEST)
    marathon.status = status
    marathon.end_at = NOW
    opened = open_received(session, gift_id, GUEST, NOW)
    assert isinstance(opened, GiftOpened)
    assert opened.prize.key == "ornament"
    assert opened.prize.serial == gift_id
    assert open_received(session, gift_id, GUEST, NOW + timedelta(days=30)) == opened
    assert wallet.balance(session, GUEST, marathon.id) == 0


def test_cabinet_and_display_keep_original_provenance(session, marathon):
    for ordinal in (1, 80, 150):
        event = _play(session, marathon, ordinal)
        on_event(session, event)
        on_event(session, event)
    on_close(session, marathon, {GUEST: 1, OTHER: 1, HOST: 3}, NOW)
    on_close(session, marathon, {GUEST: 1, OTHER: 1, HOST: 3}, NOW + timedelta(days=1))
    assert award_bond(session, marathon, HOST, BondMilestone("mochi", 30, NOW))
    assert not award_bond(
        session,
        marathon,
        HOST,
        BondMilestone("mochi", 31, NOW + timedelta(days=1)),
    )
    guest = {row.key: row for row in cabinet(session, GUEST)}
    assert set(guest) == {
        "new_year_memorial",
        "marathon_medal",
        "true_ending_crystal",
        "midnight_champion",
    }
    medal = guest["marathon_medal"]
    assert (medal.awarded_at, medal.season_id, medal.player_id, medal.source) == (
        NOW,
        marathon.id,
        GUEST,
        "natural:80",
    )
    pin = DisplayChoice(TrophySlot.PROFILE, "marathon_medal")
    right = DisplayChoice(TrophySlot.ROOM_RIGHT, "bond_mochi")
    assert not set_display(session, HOST, GUEST, pin)
    assert not set_display(session, GUEST, GUEST, right)
    for slot in TrophySlot:
        assert set_display(session, GUEST, GUEST, DisplayChoice(slot, "marathon_medal"))
        assert displayed(session, GUEST, slot) == "marathon_medal"
    assert not set_display(session, GUEST, GUEST, DisplayChoice(TrophySlot.PROFILE, None, "wrong"))
    assert set_display(
        session,
        GUEST,
        GUEST,
        DisplayChoice(TrophySlot.PROFILE, None, "marathon_medal"),
    )
    assert displayed(session, GUEST, TrophySlot.PROFILE) is None


def test_collection_grants_use_album_and_social_progress(session, marathon, fake_runs, monkeypatch):
    template = fake_runs["demo_1"]
    items = {
        f"newyear_1/{item.key}": registry.ResolvedItem(f"newyear_1/{item.key}", template, item)
        for item in trophy_items()
    }
    monkeypatch.setattr(registry, "item", items.get)
    progress.save_progress(
        session, HOST, "friendship", "club", dict.fromkeys(("nani", "hina", "rei", "souta"), 40)
    )
    rewards = {
        **{f"album_card.{number:02}": ItemSource.ALBUM for number in range(1, 37)},
        **{f"companion.{key}": ItemSource.STORY for key in BOND_TROPHIES},
    }
    session.add_all(
        [
            OwnedItem(
                player_id=HOST,
                item_id=f"newyear_1/{key}",
                source=source,
                season_id=marathon.id,
            )
            for key, source in rewards.items()
        ]
    )
    earned = ("animation_archive", "companion_keeper", "golden_kotatsu")
    for _ in range(2):
        events.emit(
            session,
            EventType.ITEM_GAINED,
            events.Involved(actor_id=HOST),
            item_id="newyear_1/album_card.36",
            source=ItemSource.ALBUM.value,
            season_id=marathon.id,
        )
    assert {trophy.key for trophy in cabinet(session, HOST)} == set(earned)
    assert set(
        session.scalars(
            select(OwnedItem.item_id).where(
                OwnedItem.player_id == HOST,
                OwnedItem.source == ItemSource.TROPHY,
            )
        )
    ) == {f"newyear_1/trophy.{key}" for key in earned}


def test_inventory_bond_trophy_is_visible_after_the_origin_run(session, marathon):
    session.add(
        OwnedItem(
            player_id=HOST,
            item_id="newyear_1/trophy.bond_mochi",
            source=ItemSource.BOND,
            acquired_at=NOW,
        )
    )
    (trophy,) = cabinet(session, HOST)
    assert (trophy.key, trophy.run_id, trophy.awarded_at, trophy.source) == (
        "bond_mochi",
        "newyear_1",
        NOW,
        "bond",
    )
    assert set_display(session, HOST, HOST, DisplayChoice(TrophySlot.PROFILE, "bond_mochi"))
    assert displayed(session, HOST, TrophySlot.PROFILE) == "bond_mochi"
    assert not award_bond(session, marathon, HOST, BondMilestone("mochi", 30, NOW))
