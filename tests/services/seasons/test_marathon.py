from datetime import date

import pytest

from nani_pix_bot.services.seasons.marathon import Progress, natural_award, releases

DECEMBER = date(2026, 12, 31)
NEW_YEAR = date(2027, 1, 1)
CATCH_UP = date(2027, 1, 9)


@pytest.mark.parametrize(
    ("threshold", "chapter"),
    [(0, 1), (10, 2), (25, 3), (40, 4), (60, 5), (80, 6), (100, 7), (125, 8), (150, 9)],
)
def test_story_boundary(threshold, chapter):
    seen = frozenset(range(1, chapter))
    for delta, expected in [(-1, ()), (0, (chapter,)), (1, (chapter,))]:
        progress = Progress(max(0, threshold + delta), seen)
        unlocked = releases(progress, NEW_YEAR, started=threshold + delta >= 0)
        assert tuple(n for post in unlocked for n in post.chapters) == expected


def test_banked_story_releases_in_order_at_new_year():
    progress = Progress(151, frozenset(range(1, 6)))
    assert releases(progress, DECEMBER) == ()
    assert [post.chapters for post in releases(progress, NEW_YEAR)] == [(6,), (7,), (8,), (9,)]


def test_catch_up_releases_only_missing_main_story_in_one_recap():
    progress = Progress(9, frozenset({1}))
    assert releases(progress, NEW_YEAR) == ()
    (recap,) = releases(progress, CATCH_UP)
    assert recap.chapters == (2, 3, 4, 5, 6)
    assert recap.recap
    caught_up = Progress(79, frozenset(range(1, 7)))
    assert releases(caught_up, CATCH_UP) == ()
    assert natural_award(79, (1,)) is None
    award = natural_award(80, (1, 2, 2))
    assert award is not None
    assert award.players == (1, 2)
    assert award.coins == 80
    assert natural_award(81, (1,)) is None


def test_empty_milestone_has_no_payouts():
    assert natural_award(80, ()) is None
    assert natural_award(150, ()) is None


def test_late_start_posts_the_opening_before_the_recap():
    opening, recap = releases(Progress(0), CATCH_UP)
    assert opening.chapters == (1,)
    assert not opening.recap
    assert recap.chapters == (2, 3, 4, 5, 6)


def test_true_ending_has_its_own_items_and_no_coin_award():
    award = natural_award(150, (10, 4))
    assert award is not None
    assert award.players == (4, 10)
    assert award.items == ("true_ending_crystal", "framed_group_picture")
    assert award.coins == 0
