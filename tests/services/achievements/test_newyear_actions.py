from datetime import date

from nani_pix_bot.services.achievements import newyear_actions as actions
from nani_pix_bot.services.achievements.newyear_progress import values


def test_album_conditions_follow_set_ownership_and_simultaneous_display():
    cards = set(range(1, 37))
    personal = set(range(19, 37))
    before = actions.album(cards - {36}, personal - {36}, {2, 3, 4}, {1})
    after = actions.album(cards, personal, set(range(1, 7)), {1, 2})
    assert before == {
        "animation_collector": 35,
        "series_complete": 3,
        "first_print": 1,
        "snack_wars": 1,
        "genre_hopper": 1,
        "private_collection": 17,
        "night_owl": 1,
        "double_feature": 0,
    }
    assert after["private_collection"] == 18
    assert after["double_feature"] == 1
    assert after["night_owl"] == 0


def test_room_layouts_use_simultaneous_categories_and_historical_trophies():
    first = actions.room_layout(
        {"screen": "projector", "bed": "moon"},
        {"medal"},
        changed=True,
        signed_portrait=False,
        has_pet=True,
    )
    second = actions.room_layout(
        {"screen": "projector", "table": "kotatsu"},
        {"remote", "snow_globe"},
        changed=True,
        signed_portrait=True,
        has_pet=False,
    )
    assert first["bedtime"] == 1
    assert not first["home_cinema"]
    assert second["exhibition"] == second["home_cinema"] == 1
    progress = values([(None, {"1": first}), (None, {"1": second})])[1]
    assert progress["interior_designer"] == 2
    assert progress["museum_curator"] == 3
    assert actions.room_visit(1, 1) == {}
    assert actions.room_visit(1, 2) == {"good_company": ["2"]}
    assert actions.shop_furniture({str(i) for i in range(12)}) == {"club_patron": 12}


def test_bonds_friendships_and_financial_actions_accept_finalized_state():
    assert actions.bonds({"yuki": 5, "mochi": 3, "mikan": 2}) == {
        "menagerie": 3,
        "bonded": 5,
        "best_buddies": 2,
    }
    assert actions.accessory_equipped(from_gift=True) == {"fashion_week": 1, "perfect_fit": 1}
    assert actions.accessory_equipped(from_gift=False)["perfect_fit"] == 0
    levels = dict.fromkeys(
        ("nani_pix", "hina", "rei", "souta"), actions.FriendshipLevel.BEST_FRIEND
    )
    assert actions.friendship(levels) == {
        "social_circle": 4,
        "closer_still": 4,
        "everyones_favorite": 4,
        "pixel_partner": 1,
        "co_captain": 1,
        "quiet_company": 1,
        "fix_it_crew": 1,
    }
    assert actions.preferred_friendships({"nani_pix", "hina", "rei"}) == {"two_birds": 3}
    assert actions.shop_purchase(date(2027, 1, 1), 0, cosmetic=True) == {
        "midnight_shopping": 1,
        "last_mandarin": 1,
    }
    assert actions.shop_purchase(date(2027, 1, 2), 1, cosmetic=True) == {
        "midnight_shopping": 0,
        "last_mandarin": 0,
    }
    assert actions.cosmetic_owned("newyear_1/name_flair.hot_tea") == {
        "winter_wardrobe": ["newyear_1/name_flair.hot_tea"],
    }
    assert actions.objectives({str(i) for i in range(10)}) == {"resolution": 10}
