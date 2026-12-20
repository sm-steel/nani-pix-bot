"""Optional synthetic interactions between completions."""

from dataclasses import dataclass
from datetime import date

from .ny27_balance_achievements import mark
from .ny27_balance_player import Player
from .ny27_balance_rules import BONDS, FRIENDSHIP, SHOP


def equip(player: Player, pet: str) -> bool:
    """Equip an owned companion before the next game activates."""
    if pet not in player.pets:
        return False
    player.active_pet = pet
    return True


def equip_accessory(player: Player) -> bool:
    """Equip an available shop, bond or gift accessory on the active pet."""
    pet = player.active_pet
    if pet is None:
        return False
    gift = any(prize.startswith("accessory") for prize in player.gift_prizes)
    if gift or player.purchases[f"accessory_{pet}"] or player.bonds[pet] >= BONDS[2]:
        player.flags.add("fashion_week")
        mark(player.flags, {"perfect_fit": gift})
        return True
    return False


@dataclass(frozen=True)
class Room:
    """Selected owned room items, with the active companion supplied separately."""

    furniture: frozenset[str] = frozenset()
    trophies: frozenset[str] = frozenset()
    posters: frozenset[int] = frozenset()
    portrait: bool = False

    @property
    def slots(self) -> set[str]:
        """Return the furniture slots changed by the layout."""
        return {key.split("_")[0] for key in self.furniture}

    def is_valid_for(self, player: Player) -> bool:
        """Check room contents against ownership and slot limits."""
        changed = any(
            (self.furniture, self.trophies, self.posters, self.portrait, player.active_pet)
        )
        owned_furniture = {key for key in player.purchases if SHOP[key].category == "furniture"}
        return all(
            (
                changed,
                self.furniture <= owned_furniture,
                len(self.slots) == len(self.furniture),
                len(self.trophies) <= 2,
                self.trophies <= player.trophies,
                len(self.posters) <= 2,
                self.posters <= player.sets,
                not self.portrait or max(player.friendship) >= FRIENDSHIP[3],
            )
        )


def save_room(player: Player, room: Room) -> bool:
    """Save a changed layout containing only eligible displays and owned furniture."""
    if not room.is_valid_for(player):
        return False
    player.room_slots = max(player.room_slots, len(room.slots))
    player.displayed_trophies.update(room.trophies)
    mark(
        player.flags,
        {
            "housewarming": True,
            "double_feature": len(room.posters) == 2,
            "bedtime": player.active_pet is not None and "bed" in room.furniture,
            "art_wall": room.portrait,
            "exhibition": room.portrait and len(room.trophies) == 2,
            "home_cinema": {"screen", "table_kotatsu"} <= room.furniture,
        },
    )
    player.settle_objectives()
    player.settle_collectibles()
    return True


def settle_actions(player: Player) -> None:
    """Update achievements reached through recorded purchases and interactions."""
    mark(
        player.flags,
        {
            "club_patron": sum(
                player.purchases[key] for key in SHOP if SHOP[key].category == "furniture"
            )
            == 12,
            "good_company": len(player.visits) >= 3,
            "generous_soul": len(player.tips) >= 2,
            "best_buddies": sum(count >= BONDS[2] for count in player.bonds.values()) >= 2,
            "lucky_dream": any(player.fortunes.get(day) == 30 for day in player.dream_wins),
        },
    )


def buy_cheapest(player: Player, day: date) -> None:
    """Spend on cheapest cosmetics first, with fixed order among ties."""
    for key in sorted(SHOP, key=lambda offer: SHOP[offer].price):
        if SHOP[key].category == "cosmetic":
            while player.buy(key, day):
                pass
