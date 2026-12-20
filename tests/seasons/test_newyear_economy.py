from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from random import Random
from threading import Barrier

import pytest
from PIL import Image
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import Session

from nani_pix_bot.commands import gifts as gifts_command
from nani_pix_bot.commands import omikuji as omikuji_command
from nani_pix_bot.models.base import Base
from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import (
    ConsumableKind,
    CurrencyReason,
    EventType,
    GameStatus,
    ItemSource,
    PixelStage,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.halloween import Hex, OmikujiDraw
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonObjective, SeasonSchedule, SeasonXp
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.definition import Reward, RewardKind, SnapshotGoalKind, run_problems
from nani_pix_bot.seasons.mechanics import OmikujiKind
from nani_pix_bot.seasons.newyear_visuals import ITEMS as VISUAL_ITEMS
from nani_pix_bot.seasons.runs.newyear_1 import RUN
from nani_pix_bot.services import events
from nani_pix_bot.services.achievements import season_progress
from nani_pix_bot.services.cosmetics import consumables, inventory, looks, previews
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import refinish, state, vote
from nani_pix_bot.services.ny27_gifts import gift_items
from nani_pix_bot.services.ny27_trophies import trophy_items
from nani_pix_bot.services.seasons import (
    conversion,
    objectives,
    omikuji,
    participation,
    progress,
    schedule,
    season_pass,
    season_shop,
)
from tests.services.achievements.fake_history import ev
from tests.services.achievements.test_season_progress import FakeSeasonHistory

THRESHOLDS = (15, 35, 60, 90, 120, 155, 195, 235, 280, 330, 390, 450)
MIDNIGHT = datetime(2026, 12, 31, 21, tzinfo=UTC)


@pytest.fixture
def marathon(session):
    return _marathon(session)


def _marathon(session):
    row = SeasonSchedule(
        run_id=RUN.run_id,
        start_at=MIDNIGHT - timedelta(days=6),
        end_at=MIDNIGHT + timedelta(days=10),
        status=SeasonStatus.ACTIVE,
        created_by=99,
    )
    player = Player(telegram_user_id=101, currency=450)
    session.add_all([row, player])
    session.flush()
    return row, player


@pytest.mark.parametrize(("tier", "threshold"), tuple(enumerate(THRESHOLDS, 1)))
def test_new_year_pass_thresholds(tier, threshold):
    run = registry.get("newyear_1")
    assert run is not None
    assert [season_pass.reached(run, threshold + offset) for offset in (-1, 0, 1)] == [
        tier - 1,
        tier,
        tier,
    ]


def _xp(session, season, player, amount):
    session.add(
        SeasonXp(
            season_id=season.id,
            player_id=player.telegram_user_id,
            amount=amount,
            source=XpSource.WIN,
        )
    )
    session.flush()


def _fund(session, season, player, amount):
    wallet.credit(
        session,
        player,
        amount,
        wallet.LedgerEntry(
            CurrencyReason.SEASON_WIN,
            season_id=season.id,
            coins=True,
        ),
    )


def _game(session, season, player, **kwargs):
    game = Game(
        season_id=season.id, starter_id=player.telegram_user_id, ended_at=MIDNIGHT, **kwargs
    )
    session.add(game)
    session.flush()
    return game


def _participation_receipt(session, season, player, *, hard_mode=False):
    game = _game(session, season, player, status=GameStatus.UNSOLVED, hard_mode=hard_mode)
    event = events.LoggedEvent(
        0, EventType.GAME_UNSOLVED, None, game.starter_id, game.id, {}, MIDNIGHT
    )
    participation.settle(session, game, season.id, event)


def test_draft_loads_but_is_unavailable_for_scheduling(session):
    assert registry.get("newyear_1") is RUN
    assert RUN.name("EN") == "One More Episode!"
    assert RUN.name("RU") == "Ещё одну серию!"
    assert {run.run_id for run in schedule.available_runs(session)} == {"sakura_1", "yokai_1"}
    request = schedule.ScheduleRequest(RUN.run_id, MIDNIGHT, MIDNIGHT + timedelta(days=1), 1)
    with pytest.raises(schedule.ScheduleRefusedError):
        schedule.schedule(session, request, MIDNIGHT)


def test_run_uses_renderer_items_and_album_reward_sources():
    for visual in VISUAL_ITEMS:
        resolved = registry.item(f"newyear_1/{visual.key}")
        assert resolved is not None
        assert resolved.item.look == visual.look
        assert resolved.item.names == visual.names
    assert RUN.content is not None
    album_rewards = {
        key: items for key, items in RUN.content.rewards.items() if key.startswith("album_cards_")
    }
    assert album_rewards == {
        "album_cards_6": ("name_flair.popcorn",),
        "album_cards_12": ("profile_banner.clubroom",),
        "album_cards_18": ("host_frame.end_credits",),
        "album_cards_24": ("title.collector",),
        "album_cards_30": ("host_transition.film_strip",),
        "album_cards_36": ("mascot_costume.first_sunrise",),
    }
    for (key,) in album_rewards.values():
        resolved = registry.item(f"newyear_1/{key}")
        assert resolved is not None
        assert resolved.item.grant_sources == {ItemSource.ALBUM, ItemSource.ADMIN}


def test_historical_album_transition_uses_the_registered_renderer(session, marathon):
    season, player = marathon
    pid = player.telegram_user_id
    key = "newyear_1/host_transition.film_strip"
    with pytest.raises(inventory.EquipRefusedError):
        inventory.equip(session, pid, key)
    request = inventory.ItemGrant(key, ItemSource.ALBUM, season.id)
    assert inventory.grant(session, pid, request)
    assert not inventory.grant(session, pid, request)
    season.status = SeasonStatus.ENDED
    resolved = inventory.equip(session, pid, key)
    for lang in ("EN", "RU"):
        job = previews.clip_job(resolved, previews.Viewer(pid, lang, "Player"))
        assert job is not None
        assert job.effect.name == "FILM_STRIP"


def test_first_walk_reads_the_activation_snapshot(session, marathon, freeze_game_clock):
    freeze_game_clock(MIDNIGHT - timedelta(days=1))
    season, host = marathon
    pid = host.telegram_user_id
    progress.save_progress(session, pid, "equipment", "companion", {"item_id": "newyear_1/mochi"})
    game = _game(session, season, host, status=GameStatus.SETUP)
    state.activate_game(session, game)
    progress.save_progress(session, pid, "equipment", "companion", {})
    state.force_unsolved(game, cause="timeout")
    assert objectives.done_keys(session, season.id, pid) == {"roll_call", "first_walk"}


def test_repeated_pass_item_is_rejected():
    duplicate = replace(RUN.tiers[1], free=Reward.item("name_flair.mandarin"))
    assert "pass item 'name_flair.mandarin' appears twice" in run_problems(
        replace(RUN, tiers=(RUN.tiers[0], duplicate, *RUN.tiers[2:]))
    )


@pytest.mark.parametrize("paid_first", [False, True])
def test_early_and_retroactive_premium_grant_exactly_once(session, marathon, paid_first):
    season, player = marathon
    if paid_first:
        assert season_pass.buy_premium(session, season, RUN, player) == []
    _xp(session, season, player, 450)
    granted = season_pass.sync(session, season, RUN, player.telegram_user_id)
    if not paid_first:
        granted += season_pass.buy_premium(session, season, RUN, player)
    assert len(granted) == 24
    assert any(g.reward == Reward.stamp() and not g.premium for g in granted)
    assert wallet.balance(session, player.telegram_user_id, season_id=season.id) == 210
    assert player.currency == 250
    assert consumables.count(session, player.telegram_user_id, ConsumableKind.CLUE_TICKET) == 1
    assert season_pass.sync(session, season, RUN, player.telegram_user_id) == []
    with pytest.raises(season_pass.PremiumRefusedError):
        season_pass.buy_premium(session, season, RUN, player)


def test_conversion_drops_odd_coin(session, marathon):
    season, player = marathon
    _fund(session, season, player, 7)
    assert conversion.convert(session, season, RUN) == conversion.Converted(1, 7, 3)
    assert player.currency == 453
    assert wallet.balance(session, player.telegram_user_id, season_id=season.id) == 0
    assert conversion.convert(session, season, RUN) == conversion.Converted(0, 0, 0)


def test_shop_prices():
    expected = {
        "name_flair": (25, 5),
        "guess_reaction": (35, 4),
        "title": (60, 3),
        "host_frame": (75, 3),
        "profile_banner": (90, 4),
        "win_effect": (100, 3),
        "host_transition": (100, 3),
        "mascot_costume": (120, 2),
        "pet_accessory": (60, 6),
    }
    for prefix, (price, count) in expected.items():
        assert [o.price for o in RUN.shop if o.key.startswith(f"{prefix}.")] == [price] * count
    assert (
        sorted(o.price for o in RUN.shop if o.key.startswith("room_furniture."))
        == [40] * 10 + [100] * 2
    )
    ticket = next(o for o in RUN.shop if o.key == "clue_token")
    assert (ticket.price, ticket.limit) == (45, 2)


def test_shared_collector_needs_each_shop_item_but_no_clue_tickets():
    player_id = 101
    grants = [
        ev(EventType.ITEM_GAINED, player_id, item_id=f"{RUN.run_id}/{offer.key}", season_id=1)
        for offer in RUN.shop
        if offer.kind is RewardKind.ITEM
    ]
    assert season_progress.collector(FakeSeasonHistory(player_id, grants[:-1], run=RUN)) == 0
    assert season_progress.collector(FakeSeasonHistory(player_id, grants, run=RUN)) == 1


def test_ticket_replay_and_accessory_without_companion(session, marathon):
    season, player = marathon
    pid = player.telegram_user_id
    ticket = next(i for i, o in enumerate(RUN.shop) if o.key == "clue_token")
    beret = next(i for i, o in enumerate(RUN.shop) if o.key == "pet_accessory.beret")
    with pytest.raises(season_shop.ShopRefusedError, match="insufficient"):
        season_shop.buy(session, season, RUN, player, beret)
    _fund(session, season, player, 200)
    first = season_shop.Selection(ticket, 0)
    second = season_shop.Selection(ticket, 1)
    season_shop.buy(session, season, RUN, player, first)
    with pytest.raises(season_shop.ShopRefusedError, match="stale"):
        season_shop.buy(session, season, RUN, player, first)
    season_shop.buy(session, season, RUN, player, second)
    with pytest.raises(season_shop.ShopRefusedError, match="sold_out"):
        season_shop.buy(session, season, RUN, player, second)
    season_shop.buy(session, season, RUN, player, beret)
    assert inventory.owns(session, pid, "newyear_1/pet_accessory.beret")
    assert consumables.count(session, pid, ConsumableKind.CLUE_TICKET) == 2
    assert wallet.balance(session, pid, season_id=season.id) == 50


def test_objective_replay_and_multi_tier_crossing(session, marathon):
    season, player = marathon
    progress = objectives.Progress(
        {
            SnapshotGoalKind.ALBUM_CARDS: 12,
            SnapshotGoalKind.ROOM_SAVES: 1,
            SnapshotGoalKind.FRIENDSHIPS: 1,
        }
    )
    granted = objectives.sync_progress(session, season, player, progress)
    assert [o.key for o in granted] == ["animation_collector", "move_in", "club_friends"]
    pid = player.telegram_user_id
    assert season_pass.row(session, season.id, pid).free_claimed == 3
    assert season_pass.xp_total(session, season.id, pid) == 80
    assert wallet.balance(session, pid, season_id=season.id) == 115
    assert objectives.sync_progress(session, season, player, progress) == []


def test_gifts_and_trophies_resolve_with_exclusive_sources():
    for catalogue, source in ((gift_items(), ItemSource.GIFT), (trophy_items(), ItemSource.TROPHY)):
        for item in catalogue:
            resolved = registry.item(f"{RUN.run_id}/{item.key}")
            assert resolved is not None
            assert resolved.item.grant_sources == {ItemSource.ADMIN, source}
            assert all(resolved.item.names[lang] for lang in ("EN", "RU"))


def test_every_shop_item_has_a_valid_preview_and_purchase_source():
    for offer in RUN.shop:
        if offer.kind is RewardKind.ITEM:
            resolved = registry.item(f"{RUN.run_id}/{offer.key}")
            assert resolved is not None
            assert looks.problems(resolved) == []
            assert resolved.item.grant_sources == {ItemSource.ADMIN, ItemSource.SHOP}


def test_story_room_and_social_receipts_drive_objectives_and_free_progress(session, marathon):
    season, player = marathon
    pid = player.telegram_user_id
    session.add_all(
        OwnedItem(
            player_id=pid,
            item_id=f"{RUN.run_id}/album_card.{i:02}",
            season_id=season.id,
            source=ItemSource.ALBUM,
        )
        for i in range(1, 13)
    )
    progress.save_progress(session, pid, "objectives", f"{season.id}/room_saves", {"count": 1})
    progress.save_progress(session, pid, "friendship", "club", {"nani": 12, "rei": 11})
    before = {
        row.objective.key: row.progress for row in objectives.status(session, season, RUN, pid)
    }
    assert (before["animation_collector"], before["move_in"], before["club_friends"]) == (12, 1, 1)
    assert "0/3" in gifts_command._menu(session, pid, "EN", 0).text
    assert "0/3" in gifts_command._menu(session, pid, "RU", 0).text
    game = _game(session, season, player, status=GameStatus.ACTIVE)
    state.force_unsolved(game, cause="timeout")
    assert {"roll_call", "animation_collector", "move_in", "club_friends"} <= objectives.done_keys(
        session, season.id, pid
    )
    assert "1/3" in gifts_command._menu(session, pid, "EN", 0).text


def test_last_objective_grants_registered_platinum_mandarin(session, marathon):
    season, player = marathon
    pid = player.telegram_user_id
    session.add_all(
        SeasonObjective(season_id=season.id, player_id=pid, objective_key=objective.key)
        for objective in RUN.objectives
        if objective.key != "move_in"
    )
    saved_layout = objectives.Progress({SnapshotGoalKind.ROOM_SAVES: 1})
    assert [o.key for o in objectives.sync_progress(session, season, player, saved_layout)] == [
        "move_in"
    ]
    assert inventory.owns(session, pid, "newyear_1/trophy.platinum_mandarin")
    assert objectives.sync_progress(session, season, player, saved_layout) == []


def test_completed_game_and_correction_pay_distinct_entitlements(session, marathon):
    season, host = marathon
    guesser = Player(telegram_user_id=102)
    session.add(guesser)
    game = _game(session, season, host, status=GameStatus.ACTIVE, current_stage=PixelStage.STAGE_2)
    state.force_unsolved(game, cause="timeout")
    assert objectives.done_keys(session, season.id, host.telegram_user_id) == {"roll_call"}
    refinish(session, game, winner_id=guesser.telegram_user_id)
    assert objectives.done_keys(session, season.id, host.telegram_user_id) == {"roll_call"}
    assert season_pass.xp_total(session, season.id, host.telegram_user_id) == 30
    assert wallet.balance(session, host.telegram_user_id, season_id=season.id) == 40
    assert objectives.done_keys(session, season.id, guesser.telegram_user_id) == {"opening_theme"}


def test_bot_host_is_excluded_and_event_only_multiplies_game_coins(session, marathon):
    season, host = marathon
    player = Player(telegram_user_id=102)
    session.add(player)
    game = _game(
        session,
        season,
        host,
        status=GameStatus.VOTING,
        hard_mode=True,
        hard_mode_turn=1,
        event_day=True,
    )
    vote.close_vote(session, game, forced_winner_id=player.telegram_user_id)
    assert season_pass.xp_total(session, season.id, host.telegram_user_id) == 0
    assert wallet.balance(session, host.telegram_user_id, season_id=season.id) == 0
    assert season_pass.xp_total(session, season.id, player.telegram_user_id) == 50
    assert wallet.balance(session, player.telegram_user_id, season_id=season.id) == 120 + 50


class _Boundary(Random):
    def __init__(self, value):
        super().__init__(0)
        self.value = value

    def random(self):
        return self.value


@pytest.mark.parametrize(
    ("point", "kind"),
    [
        (0.0, OmikujiKind.DAIKICHI),
        (0.149, OmikujiKind.DAIKICHI),
        (0.15, OmikujiKind.KICHI),
        (0.449, OmikujiKind.KICHI),
        (0.45, OmikujiKind.SHOKICHI),
        (0.799, OmikujiKind.SHOKICHI),
        (0.80, OmikujiKind.KYO),
        (0.999, OmikujiKind.KYO),
    ],
)
def test_fortune_weight_boundaries(point, kind):
    assert omikuji.pick(RUN.omikuji, _Boundary(point)).kind is kind


def test_fortune_requires_participation_and_reopens_at_moscow_midnight(session, marathon):
    season, player = marathon
    session.add(BotSettings(quiet_timezone="Europe/Moscow"))
    _participation_receipt(session, season, player, hard_mode=True)
    now = MIDNIGHT - timedelta(minutes=1)
    with pytest.raises(omikuji.OmikujiRefusedError, match="participation_required"):
        omikuji.draw(session, player, now)
    _participation_receipt(session, season, player)
    first = omikuji.draw(session, player, now, _Boundary(0.0))
    assert first.next_draw == MIDNIGHT
    with pytest.raises(omikuji.OmikujiRefusedError, match="already"):
        omikuji.draw(session, player, now, _Boundary(0.5))
    second = omikuji.draw(session, player, MIDNIGHT, _Boundary(0.9))
    assert first.local_date != second.local_date
    assert (second.prank, second.spared) == (None, False)
    assert session.scalars(select(Hex)).all() == []
    assert len(session.scalars(select(OmikujiDraw)).all()) == 2
    assert wallet.balance(session, player.telegram_user_id, season_id=season.id) == 30
    assert consumables.count(session, player.telegram_user_id, ConsumableKind.CLUE_TICKET) == 1
    assert "Sleepy misfortune" in omikuji_command.caption(second, "Player", "EN")
    assert "Сонная неудача" in omikuji_command.caption(second, "Игрок", "RU")
    season.status = SeasonStatus.CLOSING
    with pytest.raises(omikuji.OmikujiRefusedError, match="closed"):
        omikuji.draw(session, player, MIDNIGHT + timedelta(days=1))


def test_racing_fortune_insert_cannot_pay_twice(session, marathon, monkeypatch):
    season, player = marathon
    _participation_receipt(session, season, player)
    omikuji.draw(session, player, MIDNIGHT, _Boundary(0.0))
    monkeypatch.setattr(omikuji, "drawn_today", lambda *_args: None)
    with pytest.raises(omikuji.OmikujiRefusedError, match="already"):
        omikuji.draw(session, player, MIDNIGHT, _Boundary(0.0))
    assert wallet.balance(session, player.telegram_user_id, season_id=season.id) == 30
    assert consumables.count(session, player.telegram_user_id, ConsumableKind.CLUE_TICKET) == 1


@pytest.mark.parametrize("kind", list(OmikujiKind))
def test_each_new_year_fortune_has_a_readable_illustration(kind):
    slip = omikuji.slip_png(RUN.run_id, kind)
    assert slip is not None
    with Image.open(BytesIO(slip)) as picture:
        assert picture.format == "PNG"
        picture.verify()


def test_concurrent_fortune_requests_pay_once(tmp_path):
    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "fortunes.sqlite")))
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            season, player = _marathon(session)
            _participation_receipt(session, season, player)
            sid, pid = season.id, player.telegram_user_id
            session.commit()
        start = Barrier(2)

        def draw_once() -> str:
            with Session(engine) as session:
                player = session.get(Player, pid)
                assert player is not None
                start.wait(timeout=10)
                try:
                    omikuji.draw(session, player, MIDNIGHT, _Boundary(0.0))
                except omikuji.OmikujiRefusedError as rejected:
                    return rejected.refusal.value
                session.commit()
                return "paid"

        with ThreadPoolExecutor(max_workers=2) as workers:
            requests = [workers.submit(draw_once) for _ in range(2)]
            assert sorted(request.result(timeout=15) for request in requests) == ["already", "paid"]
        with Session(engine) as session:
            assert len(session.scalars(select(OmikujiDraw)).all()) == 1
            assert wallet.balance(session, pid, season_id=sid) == 30
            assert consumables.count(session, pid, ConsumableKind.CLUE_TICKET) == 1
    finally:
        engine.dispose()
