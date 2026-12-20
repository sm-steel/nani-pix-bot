"""Independent New Year specification values for the historical replay."""

from dataclasses import dataclass
from datetime import date, datetime
from random import Random
from typing import NamedTuple
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
START_AT = datetime(2026, 12, 21, 12, tzinfo=MOSCOW)
END_AT = datetime(2027, 1, 11, tzinfo=MOSCOW)
START = START_AT.date()
NEW_YEAR = date(2027, 1, 1)
CATCH_UP = date(2027, 1, 9)
END = END_AT.date()
MILESTONES = (0, 10, 25, 40, 60, 80, 100, 125, 150)
PERSONAL_CARDS = 18
GLITCHES = ("microsleep", "broken_projector", "dream_sequence", "wrong_channel")
PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")
BONDS = (0, 3, 8, 15, 30)
FRIENDSHIP = (0, 5, 12, 25, 40)
CHARACTERS = ("nani", "hina", "rei", "souta")
GIFTS = (3, 7, 12, 18, 25)
PASS_XP = (15, 35, 60, 90, 120, 155, 195, 235, 280, 330, 390, 450)
PREMIUM_PRICE = 300
WRONG_GUESSES_BEFORE_WIN = (0, 1, 3, 6, 9)


class SimulationRandom(Random):
    """Seeded randomness for reproducible synthetic inputs and fixture rewards."""


class Reward(NamedTuple):
    """XP and seasonal coins credited together."""

    xp: int
    coins: int


OBJECTIVES = {
    "roll_call": Reward(15, 15),
    "tonights_host": Reward(35, 30),
    "opening_theme": Reward(40, 35),
    "snack_break": Reward(20, 20),
    "wide_awake": Reward(40, 35),
    "animation_collector": Reward(30, 25),
    "first_walk": Reward(20, 15),
    "move_in": Reward(20, 15),
    "club_friends": Reward(30, 25),
    "regular_member": Reward(35, 30),
}


@dataclass(frozen=True)
class Stock:
    """Price, purchase cap and category of one shop offer."""

    price: int
    cap: int
    category: str


SHOP = {
    **{
        offer: Stock(price, count, "cosmetic")
        for offer, price, count in (
            ("flair", 25, 5),
            ("reaction", 35, 4),
            ("title", 60, 3),
            ("frame", 75, 3),
            ("banner", 90, 4),
            ("effect", 100, 3),
            ("transition", 100, 3),
            ("costume", 120, 2),
        )
    },
    "clue": Stock(45, 2, "clue"),
    **{
        slot: Stock(40, 1, "furniture")
        for slot in (
            "wallpaper",
            "floor",
            "table",
            "seating",
            "screen",
            "shelf",
            "light",
            "decor",
            "bed",
            "seasonal",
        )
    },
    "wallpaper_sunrise": Stock(100, 1, "furniture"),
    "table_kotatsu": Stock(100, 1, "furniture"),
    **{f"accessory_{pet}": Stock(60, 1, "accessory") for pet in PETS},
}
