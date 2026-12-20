"""Adapters from committed feature state to achievement evidence."""

from collections.abc import Mapping, Set
from datetime import date
from enum import IntEnum

from nani_pix_bot.services.achievements.newyear_progress import Evidence, PlayerEvidence, distinct

__all__ = [
    "FriendshipLevel",
    "accessory_equipped",
    "album",
    "bonds",
    "cosmetic_owned",
    "fortune",
    "friendship",
    "gift_opened",
    "gift_sent",
    "objectives",
    "preferred_friendships",
    "room_layout",
    "room_visit",
    "shop_furniture",
    "shop_purchase",
    "tip",
]


class FriendshipLevel(IntEnum):
    """Canonical relationship milestones for the achievement adapter."""

    FRIEND = 1
    CLOSE_FRIEND = 2
    BEST_FRIEND = 3


def album(
    cards: Set[int], personal: Set[int], complete_sets: Set[int], displayed_sets: Set[int]
) -> Evidence:
    """Use owned card IDs, completed set numbers and simultaneous displays."""
    return {
        "animation_collector": len(cards),
        "series_complete": len(complete_sets),
        "first_print": int(bool(personal)),
        "snack_wars": int(2 in complete_sets),
        "genre_hopper": int(4 in complete_sets),
        "private_collection": len(personal),
        "night_owl": int(3 in complete_sets and 6 not in complete_sets),
        "double_feature": int(len(displayed_sets) >= 2),
    }


def bonds(levels: Mapping[str, int]) -> Evidence:
    """Read companion ownership and the bond level of every owned companion."""
    return {
        "menagerie": len(levels),
        "bonded": max(levels.values(), default=0),
        "best_buddies": sum(level >= 3 for level in levels.values()),
    }


def accessory_equipped(*, from_gift: bool) -> Evidence:
    """An owned accessory was successfully equipped."""
    return {"fashion_week": 1, "perfect_fit": int(from_gift)}


def room_layout(
    furnished: Mapping[str, str],
    trophies: Set[str],
    changed: bool,
    signed_portrait: bool,
    has_pet: bool,
) -> Evidence:
    """A saved layout with the nondefault furniture categories and displayed objects."""
    facts: Evidence = {
        "interior_designer": len(furnished),
        "housewarming": int(changed),
        "art_wall": int(signed_portrait),
        "exhibition": int(len(trophies) >= 2 and signed_portrait),
        "bedtime": int(has_pet and "bed" in furnished),
        "home_cinema": int(
            furnished.get("screen") == "projector" and furnished.get("table") == "kotatsu"
        ),
    }
    distinct(facts, "museum_curator", trophies)
    return facts


def room_visit(visitor_id: int, owner_id: int) -> Evidence:
    """A successful visit to another player's room."""
    return {"good_company": [str(owner_id)]} if visitor_id != owner_id else {}


def shop_furniture(items: Set[str]) -> Evidence:
    """Distinct owned furniture pieces from this run's shop catalogue."""
    return {"club_patron": len(items)}


_BEST_FRIENDS = {
    "nani_pix": "pixel_partner",
    "hina": "co_captain",
    "rei": "quiet_company",
    "souta": "fix_it_crew",
}


def friendship(levels: Mapping[str, FriendshipLevel]) -> Evidence:
    """Read the current milestone for each canonical club member."""
    earned = {key: level for key, level in levels.items() if key in _BEST_FRIENDS}
    best = {key for key, level in earned.items() if level >= FriendshipLevel.BEST_FRIEND}
    return {
        "social_circle": sum(level >= FriendshipLevel.FRIEND for level in earned.values()),
        "closer_still": sum(level >= FriendshipLevel.CLOSE_FRIEND for level in earned.values()),
        "everyones_favorite": len(best),
        **{_BEST_FRIENDS[key]: 1 for key in best},
    }


def preferred_friendships(characters: Set[str]) -> Evidence:
    """Preferred friendship bonuses earned by one player in one game."""
    return {"two_birds": len(characters & _BEST_FRIENDS.keys())}


def gift_sent(sender_id: int, recipient_id: int, gift_id: int) -> PlayerEvidence:
    """A direct envelope from a player, using its permanent gift ID."""
    if sender_id == recipient_id:
        return {}
    return {
        sender_id: {"gift_exchange": [str(recipient_id)], "gift_courier": [str(gift_id)]},
        recipient_id: {"_gift_senders": [str(sender_id)]},
    }


def gift_opened() -> Evidence:
    """A received envelope was opened against its original schedule."""
    return {"first_surprise": 1}


def tip(recipient_id: int) -> Evidence:
    """A settled tip to another player."""
    return {"generous_soul": [str(recipient_id)]}


def fortune(day: date, *, great_blessing: bool) -> Evidence:
    """A fortune actually drawn on a group-local date."""
    day_key = day.isoformat()
    return {
        "fortune_seeker": [day_key],
        "_great_blessing_days": [day_key] if great_blessing else [],
    }


def cosmetic_owned(item_id: str) -> Evidence:
    """One newly owned run cosmetic, from any eligible source."""
    return {"winter_wardrobe": [item_id]}


def shop_purchase(day: date, coins_after: int, *, cosmetic: bool) -> Evidence:
    """A finalized shop purchase and the balance immediately after its debit."""
    return {
        "midnight_shopping": int(cosmetic and (day.month, day.day) == (1, 1)),
        "last_mandarin": int(coins_after == 0),
    }


def objectives(completed: Set[str]) -> Evidence:
    """The distinct one-time objectives cleared in this schedule."""
    return {"resolution": len(completed)}
