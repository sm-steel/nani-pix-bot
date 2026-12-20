"""Synthetic participant state and action settlement."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from .ny27_balance_achievements import earned, mark
from .ny27_balance_rules import (
    BONDS,
    FRIENDSHIP,
    GIFTS,
    NEW_YEAR,
    OBJECTIVES,
    PASS_XP,
    PERSONAL_CARDS,
    PETS,
    SHOP,
    Reward,
)


@dataclass
class Player:
    """Track one synthetic participant's observable outcomes."""

    premium: bool = False
    xp: int = 0
    income: Counter[str] = field(default_factory=Counter)
    spent: int = 0
    tier: int = 0
    games: list[int] = field(default_factory=list)
    days: set[date] = field(default_factory=set)
    wins: int = 0
    early_wins: int = 0
    hosts: int = 0
    clue_shares: int = 0
    glitches_seen: set[str] = field(default_factory=set)
    glitch_wins: Counter[str] = field(default_factory=Counter)
    normal_stages: set[int] = field(default_factory=set)
    last_win: int = 0
    last_host: int = 0
    personal: set[int] = field(default_factory=set)
    shared_sets: int = 0
    sets: set[int] = field(default_factory=set)
    friendship: list[int] = field(default_factory=lambda: [0] * 4)
    pets: set[str] = field(default_factory=set)
    active_pet: str | None = None
    bonds: Counter[str] = field(default_factory=Counter)
    gifts_sent: Counter[int] = field(default_factory=Counter)
    gifts_opened: int = 0
    gift_prizes: set[str] = field(default_factory=set)
    tips: set[int] = field(default_factory=set)
    fortunes: dict[date, int] = field(default_factory=dict)
    dream_wins: set[date] = field(default_factory=set)
    purchases: Counter[str] = field(default_factory=Counter)
    room_slots: int = 0
    displayed_trophies: set[str] = field(default_factory=set)
    visits: set[int] = field(default_factory=set)
    flags: set[str] = field(default_factory=set)
    objectives: set[str] = field(default_factory=set)
    trophies: set[str] = field(default_factory=set)
    clue_tickets: int = 0

    @property
    def coins(self) -> int:
        """Return coins available before conversion."""
        return self.income.total() - self.spent

    @property
    def cards(self) -> int:
        """Return the number of shared and personal cards owned."""
        return 3 * self.shared_sets + len(self.personal)

    @property
    def envelopes(self) -> int:
        """Return the total number of envelopes earned."""
        return sum(len(self.games) >= threshold for threshold in GIFTS)

    @property
    def highest_bond_level(self) -> int:
        """Return the highest bond level, with ownership at level one."""
        games = max(self.bonds.values(), default=0 if self.pets else -1)
        return sum(games >= threshold for threshold in BONDS)

    @property
    def cosmetics(self) -> int:
        """Count distinct run cosmetics, including milestone and friendship titles."""
        normal = self.tier - sum(self.tier >= tier for tier in (2, 3, 9))
        premium = self.tier - sum(self.tier >= tier for tier in (6, 9))
        premium = premium if self.premium else 0
        album = self.cards // 6
        shop = sum(
            count for key, count in self.purchases.items() if SHOP[key].category == "cosmetic"
        )
        gifts = sum(prize.startswith(("flair", "reaction")) for prize in self.gift_prizes)
        titles = int("all_nighter" in self.flags) + sum(
            value >= FRIENDSHIP[-1] for value in self.friendship
        )
        return normal + premium + album + shop + gifts + titles

    def credit(self, source: str, reward: Reward) -> None:
        """Credit a reward and settle newly reached pass tiers once."""
        self.xp += reward.xp
        self.income[source] += reward.coins
        previous = self.tier
        self.tier = sum(self.xp >= threshold for threshold in PASS_XP)
        for tier, coins in ((2, 50), (9, 80)):
            if previous < tier <= self.tier:
                self.income["normal_pass"] += coins
        if previous < 3 <= self.tier:
            self.clue_tickets += 1
        if self.premium and previous < 6 <= self.tier:
            self.income["premium_pass"] += 80

    def buy(self, offer: str, day: date) -> bool:
        """Buy a shop item when the player has the coins and stock remains."""
        stock = SHOP[offer]
        if self.purchases[offer] >= stock.cap or self.coins < stock.price:
            return False
        self.purchases[offer] += 1
        self.spent += stock.price
        self.clue_tickets += stock.category == "clue"
        mark(
            self.flags,
            {
                "last_mandarin": self.coins == 0,
                "midnight_shopping": day == NEW_YEAR and stock.category == "cosmetic",
            },
        )
        return True

    def draw_fortune(self, day: date, roll: float) -> None:
        """Draw once per day as a participant using the supplied random roll."""
        if day in self.fortunes or not self.games:
            return
        coins = next(
            (reward for limit, reward in ((0.15, 30), (0.45, 15), (0.80, 5)) if roll < limit), 0
        )
        self.fortunes[day] = coins
        self.clue_tickets += coins == 30
        self.income["fortunes"] += coins

    def share_clue(self) -> bool:
        """Consume an owned clue ticket before recording a public share."""
        if not self.clue_tickets:
            return False
        self.clue_tickets -= 1
        self.clue_shares += 1
        return True

    def add_friendship(self, preferences: tuple[bool, bool, bool, bool]) -> None:
        """Credit each character for participation and up to one preferred activity."""
        for index, preferred in enumerate(preferences):
            self.friendship[index] += 1 + 2 * preferred
        peaks = (value >= FRIENDSHIP[-1] for value in self.friendship)
        mark(
            self.flags,
            dict(
                zip(
                    ("pixel_partner", "co_captain", "quiet_company", "fix_it_crew"),
                    peaks,
                    strict=True,
                )
            ),
        )
        mark(
            self.flags,
            {
                "everyones_favorite": min(self.friendship) >= FRIENDSHIP[-1],
                "two_birds": sum(preferences) >= 3,
            },
        )

    def update_album(self, shared_sets: int) -> None:
        """Settle new shared cards and remember which sets completed first."""
        self.shared_sets = shared_sets
        complete = {
            index + 1
            for index in range(shared_sets)
            if set(range(index * 3, index * 3 + 3)) <= self.personal
        }
        mark(
            self.flags,
            {
                "first_print": bool(self.personal),
                "snack_wars": 2 in complete,
                "genre_hopper": 4 in complete,
                "private_collection": len(self.personal) == PERSONAL_CARDS,
                "night_owl": 3 in complete and 6 not in complete,
            },
        )
        self.sets = complete

    def settle_objectives(self) -> None:
        """Award each objective once after gameplay or a progress action."""
        conditions = {
            "roll_call": bool(self.games),
            "tonights_host": self.hosts >= 2,
            "opening_theme": self.early_wins > 0,
            "snack_break": self.clue_shares > 0,
            "wide_awake": bool(self.glitch_wins),
            "animation_collector": self.cards >= 12,
            "first_walk": "first_walk" in self.flags,
            "move_in": "housewarming" in self.flags,
            "club_friends": max(self.friendship) >= FRIENDSHIP[2],
            "regular_member": len(self.days) >= 3,
        }
        for key, eligible in conditions.items():
            if eligible and key not in self.objectives:
                self.credit("objectives", OBJECTIVES[key])
                self.objectives.add(key)
        if len(self.objectives) == len(OBJECTIVES):
            self.flags.add("resolution")

    def settle_collectibles(self) -> None:
        """Grant pets and trophies whose gameplay prerequisites have been met."""
        pet_conditions = (
            bool(self.games),
            self.hosts >= 5,
            self.glitch_wins.total() >= 3,
            len(self.glitches_seen) == 4,
            len(self.sets) >= 3,
            self.cards == 36,
        )
        self.pets.update(
            pet for pet, eligible in zip(PETS, pet_conditions, strict=True) if eligible
        )
        mark(
            self.trophies,
            {
                "golden_remote": self.early_wins >= 5,
                "crystal_snow_globe": len(self.days) >= 7,
                "platinum_mandarin": "resolution" in self.flags,
                "last_cup_noodles": len(self.games) >= 15,
                "broken_projector": len(self.glitch_wins) == 4,
                "golden_kotatsu": min(self.friendship) >= FRIENDSHIP[-1],
                "animation_archive": self.cards == 36,
                "companion_keeper": len(self.pets) == 6,
                "marathon_medal": "all_nighter" in self.flags,
                "true_ending_crystal": "real_ending" in self.flags,
                "new_year_memorial": bool(self.games),
            },
        )
        self.trophies.update(
            f"bond_{pet}" for pet, games in self.bonds.items() if games >= BONDS[-1]
        )

    def unlocks(self) -> set[str]:
        """Return the earned achievement tiers and singles, excluding trophy grants."""
        progress = {
            "participations": len(self.games),
            "active_days": len(self.days),
            "glitch_wins": self.glitch_wins.total(),
            "glitches_seen": len(self.glitches_seen),
            "cards": self.cards,
            "sets": len(self.sets),
            "early_wins": self.early_wins,
            "hosts": self.hosts,
            "pets": len(self.pets),
            "highest_bond": self.highest_bond_level,
            "room_slots": self.room_slots,
            "displayed_trophies": len(self.displayed_trophies),
            "friends": sum(value >= FRIENDSHIP[2] for value in self.friendship),
            "close_friends": sum(value >= FRIENDSHIP[3] for value in self.friendship),
            "gift_recipients": len(self.gifts_sent),
            "shared_clues": self.clue_shares,
            "fortunes": len(self.fortunes),
            "cosmetics": self.cosmetics,
        }
        return earned(progress, self.flags)
