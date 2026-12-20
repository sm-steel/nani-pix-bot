from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image, ImageChops
from sqlalchemy import select

from nani_pix_bot.commands import trophies
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    CurrencyParty,
    CurrencyReason,
    EventType,
    GameStatus,
    ItemSource,
    SeasonStatus,
    XpSource,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonObjective, SeasonSchedule, SeasonXp
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import events
from nani_pix_bot.services.cosmetics import inventory, looks
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.game import state
from nani_pix_bot.services.ny27_cabinet import (
    DisplayChoice,
    TrophySlot,
    cabinet,
    displayed,
    set_display,
)
from nani_pix_bot.services.ny27_gifts import GIFT_REWARDS
from nani_pix_bot.services.ny27_reward_events import on_event as award_trophies
from nani_pix_bot.services.ny27_social import companions
from nani_pix_bot.services.ny27_social.state import item_id
from nani_pix_bot.services.rooms.catalogue import (
    FURNITURE,
    RUN_ID,
    TRUE_ENDING_ART,
    TRUE_ENDING_PHOTO,
    Slot,
)
from nani_pix_bot.services.rooms.integration import core_clubroom
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT, STARTER_ITEMS, EditError, change
from nani_pix_bot.services.rooms.render import ANCHORS, clubroom_image, load_asset, room_image
from nani_pix_bot.services.seasons import dispatch, lifecycle, objectives, schedule

NOW = datetime(2027, 1, 10, 4, tzinfo=UTC)
HOST = 3
OTHER = 8
FITTED_BELL = "companions/mochi/accessories/bell.png"


@pytest.fixture
def production(session_factory, monkeypatch):
    monkeypatch.setattr(dispatch, "_handlers", {})
    to_event = events.to_event
    monkeypatch.setattr(events, "to_event", lambda row: replace(to_event(row), occurred_at=NOW))
    with session_factory() as session:
        session.add_all([Player(telegram_user_id=HOST), Player(telegram_user_id=OTHER)])
        season = SeasonSchedule(
            run_id=RUN_ID,
            start_at=NOW - timedelta(days=14),
            started_at=NOW - timedelta(days=14),
            end_at=NOW + timedelta(hours=1),
            status=SeasonStatus.ACTIVE,
            created_by=HOST,
        )
        session.add(season)
        session.flush()
        club = core_clubroom()
        assert club is not None
        yield session, season, club


def _give(session, season, player, full_id):
    assert inventory.grant(
        session, player, inventory.ItemGrant(full_id, ItemSource.ADMIN, season.id)
    )


def _render(view):
    return room_image(view.room.layout, view.asset_keys(), view.pet)


def _changed_area(one, two):
    with Image.open(BytesIO(one)) as left, Image.open(BytesIO(two)) as right:
        return ImageChops.difference(left, right).getbbox()


def test_real_catalogue_and_move_in_reward(production):
    session, season, club = production
    for key, furniture in FURNITURE.items():
        item = registry.item(key)
        assert item is not None
        assert item.item.look == furniture.asset_key
        expected = ItemSource.SHOP if furniture.price else ItemSource.STORY
        assert item.item.grant_sources - {ItemSource.ADMIN} == {expected}
    photo = registry.item(TRUE_ENDING_PHOTO)
    assert photo is not None
    assert looks.layer_path(photo).is_file()
    assert photo.item.look == TRUE_ENDING_ART
    assert not all(inventory.owns(session, HOST, key) for key in STARTER_ITEMS)
    room = club.rooms.view(session, HOST, "RU", initialize=True)
    assert all(inventory.owns(session, HOST, key) for key in STARTER_ITEMS)
    chair = f"{RUN_ID}/room_furniture.seating.gaming_chair"
    _give(session, season, HOST, chair)
    current = club.rooms.view(session, HOST, "EN")
    draft = change(current.room.layout, Slot.SEATING, chair, current.bindings())
    assert club.rooms.save(session, HOST, current.room, draft)
    saved = club.rooms.view(session, HOST, "RU")
    assert _changed_area(_render(room), _render(saved)) is not None
    assert _render(saved) == _render(club.rooms.view(session, HOST, "EN"))
    assert club.rooms.save(session, HOST, saved.room, DEFAULT_LAYOUT)
    assert objectives.done_keys(session, season.id, HOST) == {"move_in"}
    assert list(session.scalars(select(SeasonXp.amount))) == [20]
    objective_coins = select(CurrencyTransfer.amount).where(
        CurrencyTransfer.reason == CurrencyReason.SEASON_OBJECTIVE,
        CurrencyTransfer.to_player_id == HOST,
    )
    assert list(session.scalars(objective_coins)) == [15]


def _dress_mochi(session, season, player):
    _give(session, season, player, item_id("companion", "mochi"))
    assert companions.equip(session, player, "mochi")
    bell = next(reward for reward in GIFT_REWARDS if reward.key == "bell")
    _give(session, season, player, bell.item_id)
    assert companions.set_look(session, player, "bell", special=False)


def test_fitted_wardrobe_changes_the_real_room(production):
    session, season, club = production
    empty = _render(club.rooms.view(session, HOST, "EN", initialize=True))
    _dress_mochi(session, season, HOST)
    dressed = club.rooms.view(session, HOST, "EN")
    assert dressed.pet is not None
    assert dressed.pet.asset_key == "companions/mochi/sleeping.png"
    assert dressed.pet.accessory_key == FITTED_BELL
    assert load_asset(FITTED_BELL) is not None
    assert companions.set_look(session, HOST, "off", special=False)
    plain = _render(club.rooms.view(session, HOST, "EN"))
    assert _changed_area(_render(dressed), plain) is not None
    x, y, width, height = ANCHORS[Slot.PET]
    area = _changed_area(empty, plain)
    assert area is not None
    assert x <= area[0] < area[2] <= x + width
    assert y <= area[1] < area[3] <= y + height
    companions.set_hidden(session, HOST, True)
    assert _render(club.rooms.view(session, HOST, "EN")) == empty


def test_cabinet_and_editor_share_two_real_trophy_slots(production):
    session, season, club = production
    medal = f"{RUN_ID}/trophy.marathon_medal"
    crystal = f"{RUN_ID}/trophy.true_ending_crystal"
    _give(session, season, HOST, medal)
    _give(session, season, HOST, crystal)
    empty = club.rooms.view(session, HOST, "EN", initialize=True)
    left = DisplayChoice(TrophySlot.ROOM_LEFT, "marathon_medal")
    right = DisplayChoice(TrophySlot.ROOM_RIGHT, "true_ending_crystal")
    assert not set_display(session, OTHER, HOST, left)
    assert set_display(session, HOST, HOST, left)
    assert set_display(session, HOST, HOST, right)

    furnished = club.rooms.view(session, HOST, "RU")
    assert furnished.room.layout[Slot.TROPHY_1] == medal
    assert furnished.room.layout[Slot.TROPHY_2] == crystal
    with pytest.raises(EditError, match="stale"):
        club.rooms.save(session, HOST, empty.room, DEFAULT_LAYOUT)
    with (
        Image.open(BytesIO(_render(empty))) as starter,
        Image.open(BytesIO(_render(furnished))) as decorated,
    ):
        for slot in (Slot.TROPHY_1, Slot.TROPHY_2):
            x, y, width, height = ANCHORS[slot]
            box = (x, y, x + width, y + height)
            assert ImageChops.difference(starter.crop(box), decorated.crop(box)).getbbox()

    assert not set_display(
        session, HOST, HOST, DisplayChoice(TrophySlot.ROOM_RIGHT, None, expected="marathon_medal")
    )
    assert set_display(
        session,
        HOST,
        HOST,
        DisplayChoice(TrophySlot.ROOM_RIGHT, None, expected="true_ending_crystal"),
    )
    assert displayed(session, HOST, TrophySlot.ROOM_LEFT) == "marathon_medal"
    assert displayed(session, HOST, TrophySlot.ROOM_RIGHT) is None
    current = club.rooms.view(session, HOST, "EN")
    assert club.rooms.save(session, HOST, current.room, DEFAULT_LAYOUT)
    assert displayed(session, HOST, TrophySlot.ROOM_LEFT) is None
    assert displayed(session, HOST, TrophySlot.ROOM_RIGHT) is None
    assert inventory.owns(session, HOST, medal)
    assert inventory.owns(session, HOST, crystal)


@pytest.mark.parametrize(
    ("lang", "name", "buttons"),
    [
        ("EN", "Marathon Medal", ("Pin to profile", "Display on left", "Display on right")),
        (
            "RU",
            "Медаль марафона",
            ("Закрепить в профиле", "Поставить слева", "Поставить справа"),
        ),
    ],
)
def test_trophy_cabinet_shows_localized_profile_and_room_actions(production, lang, name, buttons):
    session, season, _ = production
    medal = "marathon_medal"
    _give(session, season, HOST, f"{RUN_ID}/trophy.{medal}")
    detail = trophies._detail(session, HOST, medal, lang)
    assert name in detail.text
    assert tuple(row[0].text for row in detail.rows[:-1]) == buttons
    trophies._action(session, HOST, f"{trophies.PREFIX}set:0:{medal}", lang)
    assert displayed(session, HOST, TrophySlot.PROFILE) == medal
    assert displayed(session, HOST, TrophySlot.ROOM_LEFT) is None


def test_late_shared_room_freezes_real_wardrobe_and_art(production):
    session, season, club = production
    first = Game(starter_id=HOST, season_id=season.id, status=GameStatus.UNSOLVED)
    late = Game(starter_id=OTHER, season_id=season.id, status=GameStatus.ACTIVE)
    session.add_all([first, late])
    session.flush()
    assert club.view(session, NOW).stage == 0
    session.add(
        SeasonGameCompletion(
            season_id=season.id,
            game_id=first.id,
            ordinal=149,
            completed_at=NOW,
        )
    )
    session.flush()
    session.add(
        SeasonGameParticipant(
            season_id=season.id,
            game_id=first.id,
            player_id=HOST,
            hosted=True,
        )
    )
    _dress_mochi(session, season, HOST)
    _dress_mochi(session, season, OTHER)
    season.status = SeasonStatus.CLOSING
    session.flush()
    assert club.view(session, NOW).stage == 125
    state.force_unsolved(late, cause="timeout")
    assert season.status == SeasonStatus.ENDED
    archived = club.view(session, NOW)
    assert archived.stage == archived.completed == 150
    assert [pet.player_id for pet in archived.page(0)] == [HOST, OTHER]
    assert {pet.accessory_key for pet in archived.pets} == {FITTED_BELL}
    assert all(inventory.owns(session, player, TRUE_ENDING_PHOTO) for player in (HOST, OTHER))
    for key in archived.trophy_keys:
        assert load_asset(key) is not None
    image = clubroom_image(archived, 0)
    companions.set_hidden(session, HOST, True)
    assert clubroom_image(club.view(session, NOW + timedelta(days=1)), 0) == image


def _settle_completed(session, season, host, winner=None):
    status = GameStatus.WON if winner is not None else GameStatus.UNSOLVED
    signal = EventType.GAME_WON if winner is not None else EventType.GAME_UNSOLVED
    game = Game(starter_id=host, season_id=season.id, status=status, winner_id=winner)
    session.add(game)
    session.flush()
    event = LoggedEvent(game.id, signal, winner, host, game.id, {"stage": 1}, NOW)
    assert dispatch.on_event(session, event) is dispatch.DispatchResult.TRANSACTIONAL


def _seed_trophy_standings(session, season):
    run = registry.get(RUN_ID)
    assert run is not None
    third = 11
    session.add(Player(telegram_user_id=third))
    for player_id, amount in ((HOST, 95), (OTHER, 100), (third, 20)):
        session.add(
            SeasonXp(season_id=season.id, player_id=player_id, amount=amount, source=XpSource.WIN)
        )
        session.add_all(
            SeasonObjective(season_id=season.id, player_id=player_id, objective_key=objective.key)
            for objective in run.objectives
        )
    session.add_all(
        CurrencyTransfer(
            from_type=CurrencyParty.PLAYER,
            from_player_id=sender,
            to_type=CurrencyParty.PLAYER,
            to_player_id=third,
            amount=1,
            reason=CurrencyReason.TIP,
            created_at=NOW - timedelta(minutes=1),
        )
        for sender in (HOST, HOST, OTHER)
    )
    return third


def test_early_close_awards_frozen_ties_after_last_tagged_game(production):
    session, season, _ = production
    dispatch.register(RUN_ID, award_trophies)
    _settle_completed(session, season, HOST, OTHER)
    _settle_completed(session, season, OTHER, HOST)
    _settle_completed(session, season, OTHER)
    third = _seed_trophy_standings(session, season)
    late = Game(starter_id=HOST, season_id=season.id, status=GameStatus.ACTIVE)
    session.add(late)
    session.flush()
    keys = {"midnight_champion", "engraved_remote", "engraved_coin", "engraved_clapperboard"}
    assert schedule.set_end(session, NOW, NOW) is season
    assert [transition.status for transition in lifecycle.advance(session, NOW)] == [
        SeasonStatus.CLOSING
    ]
    assert not lifecycle.podium(session, season.id)
    assert not (keys & {award.key for award in cabinet(session, HOST)})

    state.force_unsolved(late, cause="timeout")
    assert season.status == SeasonStatus.ENDED
    assert session.get(SeasonGameCompletion, (season.id, late.id)) is not None
    podium = lifecycle.podium(session, season.id)
    assert {row.player_id for row in podium if row.rank == 1} == {HOST, OTHER}
    assert {row.xp for row in podium if row.rank == 1} == {100}
    awards = {player_id: cabinet(session, player_id) for player_id in (HOST, OTHER, third)}
    for player_id in (HOST, OTHER):
        closing = {award.key: award for award in awards[player_id] if award.key in keys}
        assert closing.keys() == keys
        assert all(
            (award.player_id, award.season_id, award.awarded_at, award.source)
            == (player_id, season.id, NOW, "final_standings")
            for award in closing.values()
        )
    assert not (keys & {award.key for award in awards[third]})
    assert lifecycle.advance(session, NOW + timedelta(days=1)) == []
    assert all(cabinet(session, player_id) == saved for player_id, saved in awards.items())
