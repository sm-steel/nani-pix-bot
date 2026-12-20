from datetime import date

from nani_pix_bot.services.seasons.marathon import Progress, Release
from nani_pix_bot.services.seasons.story_awards import Completion, card_awards


def test_shared_awards_reach_existing_members_and_the_current_host_and_guesser():
    progress = Progress(10, frozenset({1, 2}))
    completion = Completion(123, date(2026, 12, 27), frozenset({1, 2}))
    awards = card_awards(
        progress, (Release((2,)),), {1: {1, 2, 3}, 2: set(), 3: {1, 2, 3}}, completion
    )
    assert awards[1].shared == (7, 8, 9)
    assert awards[2].shared == (1, 2, 3, 7, 8, 9)
    assert awards[3].shared == (7, 8, 9)
    assert len(awards[1].personal) == 1
    assert len(awards[2].personal) == 1
    assert awards[3].personal == ()
    assert awards[2].rewards == ("popcorn",)


def test_late_join_catches_up_and_retry_does_not_draw():
    progress = Progress(120, frozenset(range(1, 8)))
    completion = Completion(99, date(2027, 1, 10), frozenset({50}))
    first = card_awards(progress, (), {50: set()}, completion)[50]
    assert len(first.shared) == 18
    assert len(first.personal) == 2
    retry = Completion(99, completion.local_day, frozenset())
    assert card_awards(progress, (), {50: set(first.shared + first.personal)}, retry) == {}


def test_catch_up_never_draws_a_personal_card():
    progress = Progress(12, frozenset(range(1, 7)))
    awards = card_awards(progress, (Release((3, 4, 5, 6), recap=True),), {1: {1, 2, 3, 7, 8, 9}})
    assert len(awards[1].shared) == 12
    assert awards[1].personal == ()
    assert awards[1].rewards == ("clubroom", "end_credits")
