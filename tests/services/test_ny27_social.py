from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image, ImageOps
from sqlalchemy import select
from telegram import Message

from nani_pix_bot.commands import newyear_archive_views, social_actions, social_views
from nani_pix_bot.jobs.timers import companion_stage
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.clue_purchase import CluePurchase
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    ClueKind,
    CurrencyReason,
    EventType,
    GameStatus,
    OutboxKind,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.game_vote import GameVote
from nani_pix_bot.models.pass_vote import PassVote
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule, SeasonXp
from nani_pix_bot.seasons.runs.newyear_1 import RUN
from nani_pix_bot.services import ny27_gift_store, ny27_reward_events
from nani_pix_bot.services.achievements import newyear, newyear_games, outbox
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.game import state as game_state
from nani_pix_bot.services.ny27_cabinet import (
    DisplayChoice,
    TrophySlot,
    cabinet,
    displayed,
    set_display,
)
from nani_pix_bot.services.ny27_gifts import GiftPrize
from nani_pix_bot.services.ny27_social import art, companions, display, friendship, progress, state
from nani_pix_bot.services.ny27_social.catalogue import (
    BOND,
    FRIENDS,
    FRIENDSHIP,
    PETS,
    RUN_ID,
    level,
)
from nani_pix_bot.services.ny27_social.progress import Participation, preferred
from nani_pix_bot.services.ny27_social.state import Origin, item_id
from nani_pix_bot.services.seasons import dispatch, objectives, reconcile, story_store


@pytest.fixture
def social_run(session, monkeypatch):
    monkeypatch.setattr(
        dispatch,
        "_handlers",
        {
            RUN_ID: [progress.on_season_event, ny27_reward_events.on_event],
        },
    )
    newyear_games.register()
    now = datetime.now(UTC)
    season = SeasonSchedule(
        run_id=RUN_ID,
        start_at=now,
        end_at=now + timedelta(days=16),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add(season)
    session.add_all(Player(telegram_user_id=pid) for pid in (1, 2, 3, 4, 99))
    session.flush()
    return season


def _event(game, kind, actor=None, stage=1):
    return LoggedEvent(
        game.id, kind, actor, game.starter_id, game.id, {"stage": stage}, datetime.now(UTC)
    )


def _game(session, season, host, guessers=(), *, twist=None, bot_hosted=False):
    game = Game(
        starter_id=host,
        season_id=season.id if season else None,
        glitch_key=twist,
        status=GameStatus.ACTIVE,
        hard_mode=bot_hosted,
    )
    session.add(game)
    session.flush()
    activation = _event(game, EventType.GAME_ACTIVATED)
    if season:
        dispatch.on_event(session, activation)
    else:
        progress.on_game_event(session, activation)
    session.add_all(
        GameGuess(game_id=game.id, player_id=pid, text="title", stage=1) for pid in guessers
    )
    session.flush()
    return game


def _end(session, game, winner=None, *, stage=1):
    game.status = GameStatus.WON if winner else GameStatus.UNSOLVED
    game.ended_at = datetime.now(UTC)
    kind = EventType.GAME_WON if winner else EventType.GAME_UNSOLVED
    event = _event(game, kind, winner, stage)
    return (
        dispatch.on_event(session, event)
        if game.season_id
        else progress.on_game_event(session, event)
    )


def test_non_guess_actions_count_once_without_inflating_guesser_bonuses(session, social_run):
    game = _game(session, social_run, 99, (1,), bot_hosted=True)
    session.add_all(
        [
            CluePurchase(game_id=game.id, player_id=2, kind=ClueKind.SCREENSHOT, token_used=True),
            GameVote(game_id=game.id, voter_id=3, candidate_id=1),
            PassVote(game_id=game.id, player_id=4, stage=1),
            PassVote(game_id=game.id, player_id=4, stage=2),
        ]
    )
    session.flush()
    _end(session, game, winner=1)
    for pid in (2, 3, 4):
        assert friendship.scores(session, pid) == dict.fromkeys(FRIENDS, 1)
    assert friendship.scores(session, 99) == dict.fromkeys(FRIENDS, 0)


def test_reconcile_awards_and_announces_only_missing_progress(session, social_run):
    for _ in range(2):
        game = _game(session, social_run, 1)
        game_state.force_unsolved(game, cause="timeout")
        session.add_all(
            [
                EventLog(game_id=game.id, actor_id=2, event_type=EventType.CLUE_SHARED),
                CluePurchase(
                    game_id=game.id, player_id=3, kind=ClueKind.SCREENSHOT, token_used=True
                ),
            ]
        )
    session.flush()
    for row in outbox.pending(session, 100):
        row.posted_at = datetime.now(UTC)
    before = friendship.scores(session, 1)
    assert list(reconcile.missing_participation(session).values()) == [(2, 3), (2, 3)]
    assert friendship.scores(session, 1) == before
    assert friendship.scores(session, 2)["souta"] == 6
    assert friendship.scores(session, 3)["souta"] == 2
    pending = outbox.pending(session, 100)
    kinds = {row.kind for row in pending}
    assert {
        OutboxKind.SOCIAL_SUMMARY,
        OutboxKind.NY27_UNLOCKS,
        OutboxKind.SEASON_OBJECTIVE,
    } <= kinds
    for pid in (2, 3):
        assert newyear.progress_for(session, social_run.id, pid)["marathon_runner"] == 2
    assert reconcile.missing_participation(session) == {}
    assert outbox.pending(session, 100) == pending
    assert friendship.scores(session, 2)["souta"] == 6


def _play(session, host=1, guest=2):
    game = Game(starter_id=host)
    session.add(game)
    session.flush()
    game_state.activate_game(session, game)
    session.add(GameGuess(game_id=game.id, player_id=guest, text="title", stage=1))
    game_state.force_unsolved(game, cause="test completion")
    return game


@pytest.mark.parametrize("thresholds", [BOND, FRIENDSHIP])
def test_threshold_boundaries(thresholds):
    for rank, threshold in enumerate(thresholds, 1):
        assert level(threshold, thresholds) == rank
        if threshold:
            assert level(threshold - 1, thresholds) == rank - 1


def test_multiple_preferences_and_host_overlap():
    facts = Participation(host_id=1, guessers={2, 3, 4}, winner_id=2, stage=2, sharers={2})
    assert preferred(facts, 1) == {"hina"}
    assert preferred(facts, 2) == {"nani", "hina", "rei", "souta"}
    assert preferred(facts, 3) == {"hina"}


def test_six_unlocks_and_bot_host_exclusion(session, social_run):
    assert not companions.equip(session, 1, "mochi")
    twists = ("microsleep", "broken_projector", "dream_sequence", "wrong_channel")
    for twist in twists:
        game = _game(session, social_run, 99, (1, 99), twist=twist, bot_hosted=True)
        _end(session, game, 1)
    current = companions.collection(session, 1)
    assert current.owned == {"mochi", "yuki", "glitch"}
    assert current.active is None
    assert companions.collection(session, 99).unlocks["mikan"] == 0
    for _ in range(5):
        _end(session, _game(session, social_run, 1))
    origin = Origin(social_run.id)
    assert companions.sync_album(session, 1, origin, cards=17, completed_sets=2) == ()
    assert companions.sync_album(session, 1, origin, cards=18, completed_sets=3) == (
        item_id("companion", "kotatsu"),
    )
    assert companions.sync_album(session, 1, origin, cards=36, completed_sets=6) == (
        item_id("companion", "hoshi"),
    )
    assert companions.sync_album(session, 1, origin, cards=36, completed_sets=6) == ()
    grants = newyear.grants_for(session, social_run.id, 1)
    assert sorted(grant.tier for grant in grants if grant.key == "newyear_1.menagerie") == [1, 2, 3]
    social_run.status = SeasonStatus.ENDED
    assert companions.collection(session, 1).owned == set(PETS)


def test_bonds_follow_activation_and_continue_after_the_run(session, social_run):
    origin = Origin(social_run.id)
    companions.sync_album(session, 1, origin, cards=36, completed_sets=6)
    _end(session, _game(session, social_run, 1))
    assert companions.equip(session, 1, "mochi")
    tagged = _game(session, social_run, 2, (1, 1))
    assert companions.equip(session, 1, "hoshi")
    _end(session, tagged)
    _end(session, tagged)
    assert companions.collection(session, 1).bonds == {"mochi": 1}
    social_run.status = SeasonStatus.ENDED
    social_run.end_at = datetime.now(UTC)
    later_run = SeasonSchedule(
        run_id="sakura_1",
        start_at=social_run.end_at,
        end_at=social_run.end_at + timedelta(days=14),
        status=SeasonStatus.ACTIVE,
        created_by=1,
    )
    session.add(later_run)
    assert _play(session).season_id == later_run.id
    assert companions.collection(session, 1).bonds["hoshi"] == 1
    later_run.status = SeasonStatus.ENDED
    for pet in ("mochi", "hoshi"):
        companions.equip(session, 1, pet)
        count = companions.collection(session, 1).bonds.get(pet, 0)
        for points in range(count + 1, 31):
            ordinary = _game(session, None, 1)
            _end(session, ordinary)
            _end(session, ordinary)
            assert inventory.owns(session, 1, item_id("pet_interaction", pet)) == (points >= 3)
            assert inventory.owns(session, 1, item_id("pet_look", pet)) == (points >= 15)
            assert inventory.owns(session, 1, item_id("portrait", f"bond_{pet}")) == (points == 30)
            assert inventory.owns(session, 1, item_id("trophy", f"bond_{pet}")) == (points == 30)
    assert companions.equip(session, 1, None)
    _end(session, _game(session, None, 1))
    assert companions.collection(session, 1).bonds == {"mochi": 30, "hoshi": 30}
    bond_trophies = {trophy.key for trophy in cabinet(session, 1) if trophy.key.startswith("bond_")}
    assert bond_trophies == {"bond_mochi", "bond_hoshi"}
    assert set_display(session, 1, 1, DisplayChoice(TrophySlot.PROFILE, "bond_hoshi"))
    assert displayed(session, 1, TrophySlot.PROFILE) == "bond_hoshi"


def test_correction_grants_only_new_preferred_points_and_merges_summary(session, social_run):
    state.store(session, 2, "friendship", "club", dict.fromkeys(FRIENDS, 4))
    game = _game(session, social_run, 1, (2, 3, 4), twist="microsleep")
    session.add_all(
        EventLog(event_type=EventType.CLUE_SHARED, game_id=game.id, actor_id=2) for _ in range(2)
    )
    _end(session, game)
    assert newyear.progress_for(session, social_run.id, 2).get("two_birds", 0) < 3
    assert friendship.scores(session, 2) == {"nani": 5, "hina": 7, "rei": 5, "souta": 7}
    assert friendship.scores(session, 3) == {"nani": 1, "hina": 3, "rei": 1, "souta": 1}
    _end(session, game, 2, stage=2)
    _end(session, game, 2, stage=2)
    assert friendship.scores(session, 2) == dict.fromkeys(FRIENDS, 7)
    assert companions.collection(session, 2).unlocks["yuki"] == 1
    summary = session.scalars(
        select(AnnouncementOutbox).where(
            AnnouncementOutbox.kind == OutboxKind.SOCIAL_SUMMARY,
            AnnouncementOutbox.batch_id == -game.id,
        )
    ).one()
    assert len(summary.payload["2"]["levels"]) == 4
    grants = newyear.grants_for(session, social_run.id, 2)
    assert [grant.key for grant in grants if grant.key == "newyear_1.two_birds"] == [
        "newyear_1.two_birds"
    ]


@pytest.mark.parametrize(
    ("before", "key", "tiers"),
    [(11, "social_circle", 3), (24, "closer_still", 3), (39, "everyones_favorite", 1)],
)
def test_friendship_achievement_ranks_follow_real_game_credit(
    session, social_run, before, key, tiers
):
    state.store(session, 2, "friendship", "club", dict.fromkeys(FRIENDS, before))
    _end(session, _game(session, None, 1, (2,)))
    assert not newyear.grants_for(session, social_run.id, 2)
    game = _game(session, social_run, 1, (2,))
    _end(session, game)
    _end(session, game)
    grants = newyear.grants_for(session, social_run.id, 2)
    assert sorted(grant.tier for grant in grants if grant.key == f"newyear_1.{key}") == list(
        range(1, tiers + 1)
    )
    if key == "everyones_favorite":
        assert {grant.key for grant in grants} >= {
            f"newyear_1.{single}"
            for single in ("pixel_partner", "co_captain", "quiet_company", "fix_it_crew")
        }


def test_bond_and_game_achievements_share_one_digest_and_pay_once(session, social_run):
    _end(session, _game(session, social_run, 1))
    assert companions.equip(session, 1, "mochi")
    current = state.read(session, 1, "companion", RUN_ID)
    state.store(session, 1, "companion", RUN_ID, {**current, "bonds": {"mochi": 2}})
    game = _game(session, social_run, 1)
    _end(session, game)
    _end(session, game)
    [digest] = outbox.pending_newyear_game(session, game.id)
    grants = [session.get_one(AchievementGrant, key) for key in digest.payload["grant_ids"]]
    walk = next(grant for grant in grants if grant.key == "newyear_1.first_walk")
    assert walk.transfer_id is not None
    assert session.get_one(CurrencyTransfer, walk.transfer_id).amount == 75
    assert [(grant.tier, grant.reward) for grant in grants if grant.key == "newyear_1.bonded"] == [
        (1, 0)
    ]
    social_run.status = SeasonStatus.ENDED
    for _ in range(5):
        _end(session, _game(session, None, 1))
    assert companions.collection(session, 1).bonds["mochi"] == 8
    assert newyear.progress_for(session, social_run.id, 1)["bonded"] == 2


@pytest.mark.parametrize("lang", ["EN", "RU"])
def test_twenty_friendship_scenes_and_signed_room_rewards(session, social_run, lang):
    for who in FRIENDS:
        assert friendship.scene(session, 1, who, 1, lang)
        assert friendship.scene(session, 1, who, 2, lang) is None
        assert friendship.room_picture(session, 1, who, framed=True) is None
        assert (
            social_actions.activate(session, 1, social_actions.Action("scene", who, 3), lang)
            is None
        )
    origin = Origin(social_run.id)
    crossed = friendship.advance(session, 1, origin, base=40, preferred=set())
    assert set(crossed) == {(who, rank) for who in FRIENDS for rank in range(2, 6)}
    for who in FRIENDS:
        for rank in range(1, 6):
            replay = friendship.scene(session, 1, who, rank, lang)
            assert replay
            assert not replay.caption.startswith("social.")
            assert replay == friendship.scene(session, 1, who, rank, lang)
            if replay.art is not None:
                with Image.open(replay.art) as picture:
                    picture.verify()
        signed = friendship.room_picture(session, 1, who, framed=False)
        framed = friendship.room_picture(session, 1, who, framed=True)
        assert signed is not None
        assert signed.name == "signed.webp"
        assert framed is not None
        assert framed.name == "framed.webp"
        framed_replay = social_actions.activate(
            session, 1, social_actions.Action("framed", who, None), lang
        )
        assert isinstance(framed_replay, social_actions.Replay)
        assert framed_replay.art == framed
        with Image.open(framed) as picture:
            picture.verify()
        assert friendship.choose_title(session, 1, who)
    assert friendship.scene(session, 1, "../nani", 1, lang) is None
    assert friendship.scene(session, 1, "nani", 6, lang) is None


@pytest.mark.parametrize("lang", ["EN", "RU"])
def test_companion_menus_and_bond_replay_after_close(session, social_run, lang):
    source = social_views.pet_detail(session, 1, "mochi", lang)
    assert "0/1" in source.text
    assert len(source.keyboard.inline_keyboard) == 1
    select_pet = social_actions.Action("equip", "mochi", None)
    assert social_actions.activate(session, 1, select_pet, lang) is None
    _play(session)
    assert social_actions.activate(session, 1, select_pet, lang) is not None
    interact = social_actions.Action("play", "mochi", None)
    assert social_actions.activate(session, 1, interact, lang) is None
    social_run.status = SeasonStatus.ENDED
    for _ in range(3):
        _play(session)
    replay = social_actions.activate(session, 1, interact, lang)
    assert isinstance(replay, social_actions.Replay)
    assert replay == social_actions.activate(session, 1, interact, lang)
    assert "social.pet." not in replay.text
    before_hide = companions.collection(session, 1).bonds
    assert social_actions.activate(session, 1, social_actions.Action("hide", "on", None), lang)
    assert display.active(session, 1) is None
    assert companions.collection(session, 1).bonds == before_hide
    assert social_actions.activate(session, 1, social_actions.Action("hide", "off", None), lang)
    assert display.active(session, 1) is not None
    assert social_actions.activate(session, 1, social_actions.Action("equip", "off", None), lang)
    assert display.active(session, 1) is None


def test_real_objectives_and_mystery_gift_use_social_progress(session, social_run, monkeypatch):
    _play(session)
    assert objectives.done_keys(session, social_run.id, 1) == {"roll_call"}
    assert companions.equip(session, 1, "mochi")
    assert companions.equip(session, 2, "mochi")
    walked = _play(session)
    assert "first_walk" in objectives.done_keys(session, social_run.id, 1)
    _play(session)
    assert "club_friends" not in objectives.done_keys(session, social_run.id, 1)
    friends = _play(session)
    assert "club_friends" in objectives.done_keys(session, social_run.id, 1)
    awards = dict(
        session.execute(
            select(SeasonXp.game_id, SeasonXp.amount).where(
                SeasonXp.player_id == 1,
                SeasonXp.source == XpSource.OBJECTIVE,
                SeasonXp.amount.in_((20, 30)),
            )
        )
        .tuples()
        .all()
    )
    assert awards == {walked.id: 20, friends.id: 30}
    objective_coins = session.scalars(
        select(CurrencyTransfer.amount).where(
            CurrencyTransfer.to_player_id == 1,
            CurrencyTransfer.reason == CurrencyReason.SEASON_OBJECTIVE,
        )
    ).all()
    assert sorted(objective_coins) == [15, 15, 25, 30]
    (gift,) = ny27_gift_store.envelopes(session, 1)
    sent = ny27_gift_store.send(session, gift.id, 1, ny27_gift_store.GiftTarget(2, True))
    assert sent == ny27_gift_store.GiftSent(2, True)
    monkeypatch.setattr(ny27_gift_store, "pick_prize", lambda _held, _status: GiftPrize("scarf"))
    now = datetime.now(UTC)
    opened = ny27_gift_store.open_received(session, gift.id, 2, now)
    assert opened == ny27_gift_store.open_received(session, gift.id, 2, now)
    assert isinstance(opened, ny27_gift_store.GiftOpened)
    scarf = item_id("pet_accessory", "scarf")
    assert opened.prize.key == scarf
    assert inventory.owns(session, 2, scarf)
    assert companions.set_look(session, 2, "scarf", special=False)
    look = display.active(session, 2)
    assert look is not None
    assert look.accessory == "scarf"
    assert inventory.owns(session, 1, item_id("trophy", "new_year_memorial"))
    equipped = {grant.key for grant in newyear.grants_for(session, social_run.id, 2)}
    assert {"newyear_1.fashion_week", "newyear_1.perfect_fit"} <= equipped
    [return_gift] = [gift for gift in ny27_gift_store.envelopes(session, 2) if gift.sender_id == 2]
    social_run.status = SeasonStatus.ENDED
    ny27_gift_store.send(session, return_gift.id, 2, ny27_gift_store.GiftTarget(1, True))
    ny27_gift_store.open_received(session, return_gift.id, 1, now)
    for _ in range(2):
        assert companions.set_look(session, 1, "scarf", special=False)
    late = newyear.grants_for(session, social_run.id, 1)
    assert [grant.reward for grant in late if grant.key == "newyear_1.perfect_fit"] == [0]
    assert all(grant.key != "newyear_1.fashion_week" for grant in late)


def test_real_album_grants_unlock_objective_companions_and_trophies(
    session, social_run, set_group_tz
):
    set_group_tz("Europe/Moscow")
    story_store.register()
    before_catch_up = datetime(2027, 1, 7, 21, tzinfo=UTC)
    catch_up = before_catch_up + timedelta(days=1)
    social_run.started_at = social_run.start_at = datetime(2026, 12, 25, 21, tzinfo=UTC)
    social_run.end_at = datetime(2027, 1, 10, 21, tzinfo=UTC)
    for _ in range(18):
        game = _game(session, social_run, 1)
        game.status = GameStatus.UNSOLVED
        game.ended_at = before_catch_up
        played = replace(_event(game, EventType.GAME_UNSOLVED), occurred_at=before_catch_up)
        assert dispatch.on_event(session, played) is dispatch.DispatchResult.TRANSACTIONAL
        assert dispatch.on_event(session, played) is dispatch.DispatchResult.DUPLICATE
    before = story_store.owned_cards(session, social_run.id, 1)
    assert 18 <= len(before) < 36
    assert not inventory.owns(session, 1, item_id("companion", "hoshi"))
    story_store.advance(session, social_run, catch_up)
    owned = story_store.owned_cards(session, social_run.id, 1)
    assert owned == frozenset(range(1, 37))
    for pet in ("kotatsu", "hoshi"):
        assert inventory.owns(session, 1, item_id("companion", pet))
    assert inventory.owns(session, 1, item_id("trophy", "animation_archive"))
    assert (
        next(
            status
            for status in objectives.status(session, social_run, RUN, 1)
            if status.objective.key == "animation_collector"
        ).progress
        == 12
    )
    social_run.status = SeasonStatus.ENDED
    assert story_store.archives(session) == (social_run,)
    page = newyear_archive_views.Page("card", social_run.id, 1, 1)
    for lang in ("EN", "RU"):
        gallery = newyear_archive_views.album_view(page, owned, 1, lang)
        assert gallery is not None
        assert gallery.photo is not None


def test_companion_art_preserves_puzzle_pixels_and_supports_accessories(tmp_path, monkeypatch):
    monkeypatch.setattr(art, "ART", tmp_path)
    pets = tmp_path / "companions"
    (pets / "mochi").mkdir(parents=True)
    (pets / "accessories").mkdir()
    data = art.png(Image.new("RGB", (360, 202), "blue"))
    look = art.CompanionArt("mochi", art.Pose.CONFUSED, "bow")
    assert art.puzzle_still(data, look) == data
    art._read.cache_clear()
    Image.new("RGBA", (40, 40), "white").save(pets / "mochi" / "confused.png")
    Image.new("RGBA", (40, 40), "red").save(pets / "accessories" / "bow.png")
    plain = art.puzzle_still(data, replace(look, accessory=None))
    sample = Image.open(BytesIO(art.puzzle_still(data, look)))
    assert plain != art.png(sample)
    assert sample.width == 360
    assert sample.height > 202
    assert sample.crop((0, 0, 360, 202)).getextrema() == ((0, 0), (0, 0), (255, 255), (255, 255))
    assert sample.getpixel((354, 202 + (sample.height - 202) // 2)) == (255, 0, 0, 255)
    art._read.cache_clear()


@pytest.mark.parametrize("pet", PETS)
def test_production_companion_art_uses_fitted_accessory(pet):
    directory = art.ART / "companions" / pet
    for pose in art.Pose:
        with Image.open(directory / f"{pose}.png") as sprite:
            sprite.verify()
    with (
        Image.open(directory / "idle.png") as base,
        Image.open(directory / "accessories" / "scarf.png") as scarf,
    ):
        dressed = Image.alpha_composite(base.convert("RGBA"), scarf.convert("RGBA"))
    size = (112, 112)
    bounds = dressed.getbbox()
    assert bounds is not None
    expected = ImageOps.contain(dressed.crop(bounds), size, Image.Resampling.LANCZOS)
    actual = art.sprite(art.CompanionArt(pet, art.Pose.IDLE, "scarf"), size)
    naked = art.sprite(art.CompanionArt(pet, art.Pose.IDLE), size)
    assert actual is not None
    assert naked is not None
    assert actual.tobytes() == expected.tobytes()
    assert actual.tobytes() != naked.tobytes()


async def test_confused_companion_edits_existing_media_once(monkeypatch):
    context = MagicMock(bot_data={})
    message = MagicMock(spec=Message)
    message.edit_media = AsyncMock()
    message.caption = "Existing game caption"
    message.caption_entities = ()
    monkeypatch.setattr(companion_stage, "_render", lambda *_: b"existing stage with companion")
    companion_stage.remember(context, message)
    await companion_stage.confused(context, 1)
    await companion_stage.confused(context, 1)
    message.edit_media.assert_awaited_once()
    edit = message.edit_media.await_args
    assert edit is not None
    assert edit.args[0].caption == message.caption
    assert edit.kwargs["reply_markup"] == message.reply_markup
    context.bot.send_photo.assert_not_called()


@pytest.mark.parametrize(
    ("lang", "name", "slot"),
    [("ru", "Котацу", "Аксессуары питомцев"), ("en", "Kotatsu", "Pet accessories")],
)
def test_accessory_guidance(session, social_run, lang, name, slot):
    from nani_pix_bot.commands import cosmetics, season_shop
    from nani_pix_bot.models.enums import ItemSource
    from nani_pix_bot.seasons import registry
    from nani_pix_bot.services.seasons import season_shop as shop

    _play(session)
    assert companions.equip(session, 1, "mochi")
    cape = item_id("pet_accessory", "cape")
    assert inventory.grant(session, 1, inventory.ItemGrant(cape, ItemSource.SHOP, social_run.id))
    menu, _ = cosmetics._menu(session, 1, lang)
    assert slot in menu
    assert menu.count("/title") == 1
    assert menu.count("/companions") >= 2
    resolved = registry.item(cape)
    assert resolved
    assert name in cosmetics._item_view(1, resolved, False, lang)[0]
    rows = shop.stock(session, social_run, RUN, 1)
    index = next(i for i, row in enumerate(rows) if row.item_id == cape)
    offer = season_shop._offer(session, social_run.id, 1, index, lang)
    assert isinstance(offer, season_shop._Offer)
    assert name in offer.text
    assert "/cosmetics" in social_views.pet_detail(session, 1, "mochi", lang).text
    assert not companions.set_look(session, 1, "cape", special=False)
    assert inventory.grant(
        session,
        1,
        inventory.ItemGrant(item_id("pet_accessory", "beret"), ItemSource.SHOP, social_run.id),
    )
    panel = social_views.pet_detail(session, 1, "mochi", lang)
    assert "/cosmetics" not in panel.text
    assert any(
        "accessory:beret" in str(row[0].callback_data) for row in panel.keyboard.inline_keyboard
    )
    assert companions.set_look(session, 1, "beret", special=False)
