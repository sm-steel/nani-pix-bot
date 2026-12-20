"""Witness every catalogue unlock through synthetic completions and actions."""

from scripts.ny27_balance_achievements import ALL_UNLOCKS, LADDERS, SHOWCASES, SINGLES
from scripts.ny27_balance_actions import Room, equip, equip_accessory, save_room, settle_actions
from scripts.ny27_balance_game import Game
from scripts.ny27_balance_replay import GIFT_POOL, Replay
from scripts.ny27_balance_rules import GLITCHES, NEW_YEAR, SHOP, START, SimulationRandom
from scripts.ny27_balance_scenarios import SCENARIOS


def _play_stretch() -> Replay:
    replay = Replay(SimulationRandom(539))
    for ordinal, day in enumerate(SCENARIOS["stretch"].dates(), start=1):
        replay.advance(day)
        for player in replay.players.values():
            player.draw_fortune(day, 0.01)
        _play_round(replay, ordinal)
        if ordinal == 1:
            assert equip(replay.players[1], "mochi")
        if ordinal == 4:
            assert equip(replay.players[1], "yuki")
        if ordinal == 6:
            assert equip(replay.players[1], "glitch")
        if ordinal == 15:
            assert equip(replay.players[1], "mochi")
        if day == NEW_YEAR:
            replay.players[1].buy("flair", day)
    return replay


def _play_round(replay: Replay, ordinal: int) -> None:
    day = replay.day
    hosting = ordinal == 1 or ordinal % 10 == 0
    glitch, stage = {
        2: ("dream_sequence", 2),
        3: ("broken_projector", 3),
        4: ("wrong_channel", 1),
        5: ("microsleep", 5),
        6: ("microsleep", 2),
        7: ("wrong_channel", 1),
    }.get(ordinal, (None, 1 + ordinal % 5))
    if day == NEW_YEAR:
        glitch = "dream_sequence"
    if ordinal in (8, 9):
        glitch = GLITCHES[ordinal % 4]
    host = 1 if hosting else 5
    guessers = frozenset(range(1, 6)) - {host}
    if not hosting and stage in (1, 2):
        guessers = frozenset(range(1, stage + 1))
    sharers = frozenset({2, 3} if hosting else {1, 2}) & guessers
    replay.complete(
        Game(
            day,
            day,
            host,
            guessers,
            None if hosting else 1,
            0 if hosting else stage,
            glitch,
            clue_sharers=sharers,
        )
    )


def _visit_and_gift(replay: Replay) -> None:
    for peer in (2, 3, 4):
        replay.visit_room(1, peer)
        replay.record_tip(1, peer)
        assert replay.send_gift(1, peer)
        assert replay.send_gift(peer, 1)
        assert replay.open_gift(peer) in GIFT_POOL
        assert replay.open_gift(1) in GIFT_POOL
    assert equip_accessory(replay.players[1])


def _finish_room(replay: Replay) -> None:
    player = replay.players[1]
    furniture = {offer for offer, stock in SHOP.items() if stock.category == "furniture"}
    for offer in sorted(furniture):
        assert player.buy(offer, replay.day)
    furniture -= {"wallpaper_sunrise", "table"}
    trophies = sorted(player.trophies)[:6]
    for pair in (trophies[:2], trophies[2:4], trophies[4:6]):
        room = Room(frozenset(furniture), frozenset(pair), frozenset({1, 2}), portrait=True)
        assert save_room(player, room)


def _spend_exact_balance() -> set[str]:
    replay = Replay(SimulationRandom(539))
    replay.complete(Game(START, START, 1, frozenset()))
    player = replay.players[1]
    assert equip(player, "mochi")
    assert save_room(player, Room())
    for offer in ("flair", "reaction", "reaction"):
        assert player.buy(offer, START)
    assert player.coins == 0
    assert not player.buy("flair", START)
    return player.unlocks()


def test_all_108_unlocks_have_reachable_witnesses():
    replay = _play_stretch()
    _visit_and_gift(replay)
    _finish_room(replay)
    player = replay.players[1]
    settle_actions(player)
    replay.close()
    witnessed = player.unlocks() | _spend_exact_balance()
    assert len(LADDERS) == 18
    assert len(SINGLES) == 54
    assert len(ALL_UNLOCKS) == 108
    assert witnessed == ALL_UNLOCKS
    assert "true_ending_crystal" in player.trophies
    assert "midnight_champion" in player.trophies


def test_exactly_the_twelve_showcase_singles_pay():
    assert len(SHOWCASES) == 12
    assert SHOWCASES <= SINGLES
    assert {
        "snack_break",
        "all_nighter",
        "color_theory",
        "master_tuner",
        "first_print",
        "private_collection",
        "nail_biter",
        "sharp_eyes",
        "first_walk",
        "best_buddies",
        "housewarming",
        "club_patron",
    } == SHOWCASES


def test_gifts_can_be_sent_and_opened_after_close_without_changing_xp():
    replay = Replay(SimulationRandom(539))
    for _ in range(3):
        replay.complete(Game(START, START, 1, frozenset({2})))
    assert not replay.send_gift(1, 1)
    assert not replay.send_gift(1, 3)
    replay.close()
    xp = replay.players[2].xp
    assert replay.send_gift(1, 2)
    assert not replay.send_gift(1, 2)
    assert replay.open_gift(2) in GIFT_POOL
    assert replay.open_gift(2) is None
    assert "first_surprise" in replay.players[2].unlocks()
    assert replay.players[2].xp == xp
