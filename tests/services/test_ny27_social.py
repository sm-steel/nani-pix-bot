from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select

from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import EventType, GameStatus, OutboxKind, SeasonStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.ny27_social import art, companions, friendship, progress, state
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
from nani_pix_bot.services.seasons import dispatch


@pytest.fixture
def social_run(session, monkeypatch):
    base = registry.get("sakura_1")
    assert base is not None
    run = replace(base, run_id=RUN_ID, items=())
    monkeypatch.setattr(registry, "all_runs", lambda: {RUN_ID: run})
    monkeypatch.setattr(dispatch, "_handlers", {RUN_ID: [progress.on_season_event]})
    registry.all_items.cache_clear()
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
    yield season
    registry.all_items.cache_clear()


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


def test_correction_grants_only_new_preferred_points_and_merges_summary(session, social_run):
    state.store(session, 2, "friendship", "club", dict.fromkeys(FRIENDS, 4))
    game = _game(session, social_run, 1, (2, 3, 4), twist="microsleep")
    session.add_all(
        EventLog(event_type=EventType.CLUE_SHARED, game_id=game.id, actor_id=2) for _ in range(2)
    )
    _end(session, game)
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


@pytest.mark.parametrize("lang", ["EN", "RU"])
def test_twenty_friendship_scenes_and_signed_room_rewards(session, social_run, lang):
    for who in FRIENDS:
        assert friendship.scene(session, 1, who, 1, lang)
        assert friendship.scene(session, 1, who, 2, lang) is None
        assert friendship.room_picture(session, 1, who, framed=True) is None
    origin = Origin(social_run.id)
    crossed = friendship.advance(session, 1, origin, base=40, preferred=set())
    assert set(crossed) == {(who, rank) for who in FRIENDS for rank in range(2, 6)}
    for who in FRIENDS:
        for rank in range(1, 6):
            replay = friendship.scene(session, 1, who, rank, lang)
            assert replay
            assert not replay.caption.startswith("social.")
            assert replay == friendship.scene(session, 1, who, rank, lang)
        signed = friendship.room_picture(session, 1, who, framed=False)
        framed = friendship.room_picture(session, 1, who, framed=True)
        assert signed is not None
        assert signed.name == "signed.webp"
        assert framed is not None
        assert framed.name == "portrait.webp"
        assert friendship.choose_title(session, 1, who)
    assert friendship.scene(session, 1, "../nani", 1, lang) is None
    assert friendship.scene(session, 1, "nani", 6, lang) is None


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
    assert sample.getpixel((358, sample.height - 2)) == (255, 0, 0, 255)
    art._read.cache_clear()
