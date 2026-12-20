"""Catalogue for the New Year marathon gallery."""

from dataclasses import dataclass
from typing import Literal

from nani_pix_bot.models.enums import Rarity
from nani_pix_bot.services.achievements.definitions import Definition, History, Kind

RUN_ID = "newyear_1"
GALLERY_PAYLOAD = "ach_newyear"
B, S, G = Rarity.BRONZE, Rarity.SILVER, Rarity.GOLD


@dataclass(frozen=True)
class Slot:
    """One emblem and its earnable tiers."""

    category: str
    emblem: str
    definition: Definition

    @property
    def key(self) -> str:
        """Local achievement key used by progress facts."""
        return self.definition.key.removeprefix(f"{RUN_ID}.")


def _unused_progress(_history: History) -> int:
    return 0


def _slot(
    category: str,
    ids: tuple[str, str],
    tiers: tuple[int, ...],
    rarities: tuple[Rarity, ...],
    policy: Literal["hidden", "showcase"] | None = None,
) -> Slot:
    key, emblem = ids
    definition = Definition(
        f"{RUN_ID}.{key}",
        Kind.SEASON,
        tiers,
        rarities,
        frozenset(),
        _unused_progress,
        hidden=policy == "hidden",
        run_id=RUN_ID,
        pays_currency=policy == "showcase",
    )
    return Slot(category, emblem, definition)


SLOTS = (
    _slot("marathon", ("marathon_runner", "sneakers"), (3, 12, 25), (B, S, G)),
    _slot("marathon", ("club_regular", "calendar"), (2, 5, 8), (B, S, G)),
    _slot("marathon", ("snack_break", "chips"), (1,), (S,), "showcase"),
    _slot("marathon", ("front_row", "seat"), (1,), (B,)),
    _slot("marathon", ("overtime", "clock"), (1,), (S,)),
    _slot("marathon", ("all_nighter", "thermos"), (1,), (G,), "showcase"),
    _slot("marathon", ("post_credits", "reel"), (1,), (G,), "hidden"),
    _slot("marathon", ("the_real_ending", "sunrise"), (1,), (S,), "hidden"),
    _slot("glitches", ("wide_awake", "eyes"), (1, 3, 6), (B, S, G)),
    _slot("glitches", ("signal_restored", "antenna"), (2, 3, 4), (B, S, G)),
    _slot("glitches", ("color_theory", "prism"), (1,), (S,), "showcase"),
    _slot("glitches", ("tech_support", "wrench"), (1,), (B,)),
    _slot("glitches", ("no_spoilers", "tape"), (1,), (S,)),
    _slot("glitches", ("master_tuner", "dial"), (4,), (G,), "showcase"),
    _slot("glitches", ("five_more_minutes", "alarm"), (1,), (G,), "hidden"),
    _slot("glitches", ("wrong_anime_right_answer", "remote"), (1,), (S,), "hidden"),
    _slot("album", ("animation_collector", "portfolio"), (6, 18, 36), (B, S, G)),
    _slot("album", ("series_complete", "binder"), (1, 3, 6), (B, S, G)),
    _slot("album", ("first_print", "print"), (1,), (S,), "showcase"),
    _slot("album", ("snack_wars", "noodles"), (1,), (B,)),
    _slot("album", ("genre_hopper", "mask"), (1,), (S,)),
    _slot("album", ("private_collection", "lock"), (18,), (G,), "showcase"),
    _slot("album", ("night_owl", "owl"), (1,), (G,), "hidden"),
    _slot("album", ("double_feature", "frames"), (1,), (S,), "hidden"),
    _slot("gameplay", ("opening_theme", "microphone"), (1, 3, 5), (B, S, G)),
    _slot("gameplay", ("club_host", "clipboard"), (1, 3, 6), (B, S, G)),
    _slot("gameplay", ("nail_biter", "thread"), (1,), (S,), "showcase"),
    _slot("gameplay", ("solo_act", "spotlight"), (1,), (B,)),
    _slot("gameplay", ("back_to_back", "dominoes"), (1,), (S,)),
    _slot("gameplay", ("sharp_eyes", "lens"), (5,), (G,), "showcase"),
    _slot("gameplay", ("plot_twist", "arrow"), (1,), (G,), "hidden"),
    _slot("gameplay", ("full_house", "sofa"), (1,), (S,), "hidden"),
    _slot("companions", ("menagerie", "paw"), (1, 3, 6), (B, S, G)),
    _slot("companions", ("bonded", "heart"), (2, 3, 5), (B, S, G)),
    _slot("companions", ("first_walk", "leash"), (1,), (S,), "showcase"),
    _slot("companions", ("fashion_week", "bow"), (1,), (B,)),
    _slot("companions", ("bedtime", "moon"), (1,), (S,)),
    _slot("companions", ("best_buddies", "double_paw"), (2,), (G,), "showcase"),
    _slot("companions", ("snow_day", "snowflake"), (1,), (G,), "hidden"),
    _slot("companions", ("pixel_twins", "pixels"), (1,), (S,), "hidden"),
    _slot("rooms", ("interior_designer", "brush"), (2, 5, 10), (B, S, G)),
    _slot("rooms", ("museum_curator", "plinth"), (1, 3, 5), (B, S, G)),
    _slot("rooms", ("housewarming", "door"), (1,), (S,), "showcase"),
    _slot("rooms", ("art_wall", "signature"), (1,), (B,)),
    _slot("rooms", ("exhibition", "museum"), (1,), (S,)),
    _slot("rooms", ("club_patron", "chandelier"), (12,), (G,), "showcase"),
    _slot("rooms", ("home_cinema", "projector"), (1,), (G,), "hidden"),
    _slot("rooms", ("good_company", "keys"), (3,), (S,), "hidden"),
    _slot("friendship", ("social_circle", "circle"), (1, 2, 4), (B, S, G)),
    _slot("friendship", ("closer_still", "ribbon"), (1, 2, 4), (B, S, G)),
    _slot("friendship", ("pixel_partner", "wand"), (1,), (S,)),
    _slot("friendship", ("co_captain", "star"), (1,), (B,)),
    _slot("friendship", ("quiet_company", "headphones"), (1,), (S,)),
    _slot("friendship", ("fix_it_crew", "pliers"), (1,), (G,)),
    _slot("friendship", ("everyones_favorite", "bouquet"), (4,), (G,), "hidden"),
    _slot("friendship", ("two_birds", "birds"), (3,), (S,), "hidden"),
    _slot("gifts", ("gift_exchange", "box"), (1, 2, 3), (B, S, G)),
    _slot("gifts", ("helping_hand", "hand"), (1, 3, 5), (B, S, G)),
    _slot("gifts", ("first_surprise", "confetti"), (1,), (S,)),
    _slot("gifts", ("generous_soul", "coin"), (2,), (B,)),
    _slot("gifts", ("gift_courier", "sled"), (3,), (S,)),
    _slot("gifts", ("power_of_friendship", "spark"), (1,), (G,)),
    _slot("gifts", ("return_to_sender", "envelope"), (1,), (G,), "hidden"),
    _slot("gifts", ("perfect_fit", "mitten"), (1,), (S,), "hidden"),
    _slot("new_year", ("fortune_seeker", "slip"), (2, 5, 9), (B, S, G)),
    _slot("new_year", ("winter_wardrobe", "hanger"), (2, 4, 6), (B, S, G)),
    _slot("new_year", ("new_calendar", "page"), (1,), (S,)),
    _slot("new_year", ("midnight_shopping", "bag"), (1,), (B,)),
    _slot("new_year", ("perfect_timing", "bells"), (2,), (S,)),
    _slot("new_year", ("resolution", "list"), (10,), (G,)),
    _slot("new_year", ("last_mandarin", "mandarin"), (1,), (G,), "hidden"),
    _slot("new_year", ("lucky_dream", "fuji"), (1,), (S,), "hidden"),
)
BY_KEY = {slot.definition.key: slot for slot in SLOTS}
CATEGORIES = tuple(dict.fromkeys(slot.category for slot in SLOTS))
