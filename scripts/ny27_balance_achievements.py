"""Achievement thresholds and showcase eligibility for the independent replay."""

LADDERS = {
    "participations": (3, 12, 25),
    "active_days": (2, 5, 8),
    "glitch_wins": (1, 3, 6),
    "glitches_seen": (2, 3, 4),
    "cards": (6, 18, 36),
    "sets": (1, 3, 6),
    "early_wins": (1, 3, 5),
    "hosts": (1, 3, 6),
    "pets": (1, 3, 6),
    "highest_bond": (2, 3, 5),
    "room_slots": (2, 5, 10),
    "displayed_trophies": (1, 3, 5),
    "friends": (1, 2, 4),
    "close_friends": (1, 2, 4),
    "gift_recipients": (1, 2, 3),
    "shared_clues": (1, 3, 5),
    "fortunes": (2, 5, 9),
    "cosmetics": (2, 4, 6),
}

# Each row contains the six single achievements in one category.
SINGLE_GROUPS = (
    ("snack_break", "front_row", "overtime", "all_nighter", "post_credits", "real_ending"),
    (
        "color_theory",
        "tech_support",
        "no_spoilers",
        "master_tuner",
        "five_more_minutes",
        "wrong_anime_right_answer",
    ),
    (
        "first_print",
        "snack_wars",
        "genre_hopper",
        "private_collection",
        "night_owl",
        "double_feature",
    ),
    ("nail_biter", "solo_act", "back_to_back", "sharp_eyes", "plot_twist", "full_house"),
    ("first_walk", "fashion_week", "bedtime", "best_buddies", "snow_day", "pixel_twins"),
    ("housewarming", "art_wall", "exhibition", "club_patron", "home_cinema", "good_company"),
    (
        "pixel_partner",
        "co_captain",
        "quiet_company",
        "fix_it_crew",
        "everyones_favorite",
        "two_birds",
    ),
    (
        "first_surprise",
        "generous_soul",
        "gift_courier",
        "power_of_friendship",
        "return_to_sender",
        "perfect_fit",
    ),
    (
        "new_calendar",
        "midnight_shopping",
        "perfect_timing",
        "resolution",
        "last_mandarin",
        "lucky_dream",
    ),
)
SINGLES = frozenset().union(*SINGLE_GROUPS)
SHOWCASES = frozenset(
    {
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
    }
)
ALL_UNLOCKS = SINGLES | {f"{key}:{tier}" for key in LADDERS for tier in (1, 2, 3)}


def earned(progress: dict[str, int], singles: set[str]) -> set[str]:
    """Return all threshold tiers and earned singles."""
    tiers = {
        f"{key}:{tier}"
        for key, thresholds in LADDERS.items()
        for tier, threshold in enumerate(thresholds, 1)
        if progress[key] >= threshold
    }
    return tiers | (singles & SINGLES)


def mark(flags: set[str], conditions: dict[str, bool]) -> None:
    """Record all satisfied one-time conditions."""
    flags.update(key for key, condition in conditions.items() if condition)
