from datetime import date

import pytest

from nani_pix_bot.services.rooms.clubroom import (
    TRUE_ENDING_PHOTO,
    ClubroomProgress,
    ClubroomScene,
    ParticipantPet,
    clubroom_scene,
    true_ending_grants,
)

JAN_1 = date(2027, 1, 1)


@pytest.mark.parametrize(
    ("count", "stage", "goal"),
    [
        (0, 0, 10),
        (9, 0, 10),
        (10, 10, 25),
        (25, 25, 40),
        (40, 40, 60),
        (60, 60, 80),
        (79, 60, 80),
        (80, 80, 100),
        (100, 100, 125),
        (125, 125, 150),
        (149, 125, 150),
        (150, 150, None),
        (151, 150, None),
    ],
)
def test_natural_stage_boundaries(count, stage, goal):
    scene = clubroom_scene(ClubroomProgress(count), JAN_1)
    assert scene.stage == stage
    assert scene.next_goal == goal


def test_january_gate_banks_progress_and_catch_up_does_not_change_room():
    banked = clubroom_scene(ClubroomProgress(150), date(2026, 12, 31))
    assert banked.stage == 60
    assert "January 1" in banked.caption("EN")
    assert clubroom_scene(ClubroomProgress(0), date(2027, 1, 9)).stage == 0


def test_snapshot_round_trip_keeps_captions_and_repeated_species():
    pets = tuple(ParticipantPet(i, "mochi", "pets/mochi.png") for i in range(12, 0, -1))
    live = clubroom_scene(ClubroomProgress(150, pets), JAN_1)
    frozen = ClubroomScene.from_payload(live.freeze().to_payload())
    assert frozen.page(0) == tuple(reversed(pets[-8:]))
    assert len(frozen.page(1)) == 4
    assert not frozen.page(2)
    assert all(frozen.caption(lang) for lang in ("ru", "en"))
    assert frozen.caption("RU") == frozen.caption("ru") != frozen.caption("EN")
    assert frozen != clubroom_scene(ClubroomProgress(151), JAN_1)
    assert not clubroom_scene(ClubroomProgress(150), JAN_1).page(0)


def test_true_ending_grant_uses_crossing_contributors():
    assert true_ending_grants(125, 125, [3, 5]) == ()
    assert true_ending_grants(125, 150, [5, 3, 5]) == (
        (3, TRUE_ENDING_PHOTO),
        (5, TRUE_ENDING_PHOTO),
    )
    assert true_ending_grants(150, 150, [3, 5, 7]) == ()
