from datetime import date

import pytest
from PIL import Image

from nani_pix_bot.services.seasons.ending_album import (
    ALBUM,
    ALBUM_ITEMS,
    CARDS,
    draw_cards,
    rewards_crossed,
    shared_cards,
)
from nani_pix_bot.services.seasons.story_content import ASSETS


def test_album_uses_six_sets_in_order_and_excludes_bonus_story():
    assert [len(group.cards) for group in ALBUM] == [6] * 6
    assert [card.number for group in ALBUM for card in group.cards] == list(range(1, 37))
    assert shared_cards((1, 6, 7, 8, 9)) == (1, 2, 3, 31, 32, 33)


def test_album_items_have_bilingual_names_and_display_assets():
    assert len(ALBUM_ITEMS) == 36
    for number, item in enumerate(ALBUM_ITEMS, 1):
        assert item.key == f"album_card.{number:02}"
        assert item.look == f"album/{number:02}.webp"
        assert item.names["EN"] != item.names["RU"]


@pytest.mark.parametrize("card", CARDS, ids=lambda card: f"{card.number:02}")
def test_packaged_ending_cards_are_wide_webp(card):
    with Image.open(ASSETS / card.asset) as image:
        assert image.format == "WEBP"
        assert image.size == (1536, 864)
        image.verify()


@pytest.mark.parametrize(("day", "count"), [(8, 1), (9, 2), (10, 2), (11, 1)])
def test_double_draw_uses_local_completion_day(day, count):
    assert len(draw_cards(frozenset(), date(2027, 1, day))) == count


def test_all_36_cards_are_obtainable_with_18_completions():
    owned = set(shared_cards(range(1, 7)))
    for _ in range(18):
        earned = draw_cards(owned, date(2027, 1, 8), choose=lambda n: n - 1)
        assert earned
        assert not owned.intersection(earned)
        owned.update(earned)
    assert owned == set(range(1, 37))
    assert draw_cards(owned, date(2027, 1, 9)) == ()


def test_final_odd_card_is_awarded_during_double_draw():
    owned = set(range(1, 36))
    assert draw_cards(owned, date(2027, 1, 10)) == (36,)


def test_reward_grants_cover_all_crossed_thresholds():
    assert rewards_crossed(5, 31) == (
        "popcorn",
        "clubroom",
        "end_credits",
        "collector",
        "film_strip",
    )
    assert rewards_crossed(31, 36) == ("first_sunrise",)
    assert rewards_crossed(36, 36) == ()
