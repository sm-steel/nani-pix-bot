"""Mystery gift catalogue and draw rules for the New Year marathon."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from nani_pix_bot.models.enums import CosmeticSlot, ItemSource, SeasonStatus
from nani_pix_bot.seasons.definition import Item
from nani_pix_bot.services.i18n import t

__all__ = ["gift_items"]

GIFT_THRESHOLDS = (3, 7, 12, 18, 25)
EXHAUSTED_COIN_AWARD = 30
RUN_ID = "newyear_1"

_SLOTS = {
    "decor": CosmeticSlot.DECOR,
    "pet_accessory": CosmeticSlot.PET_ACCESSORY,
    "postcard": CosmeticSlot.POSTCARD,
    "flair": CosmeticSlot.NAME_FLAIR,
    "reaction": CosmeticSlot.GUESS_REACTION,
}
_LOOKS = {"ribbon": "🎀", "candy": "🍬", "surprise": "😱", "gratitude": "🙏"}


@dataclass(frozen=True)
class GiftReward:
    """A permanent collectible in the mystery gift pool."""

    key: str
    category: Literal["decor", "pet_accessory", "postcard", "flair", "reaction"]

    @property
    def item_id(self) -> str:
        """Historical inventory id for this reward."""
        key = self.key if self.category == "pet_accessory" else f"gift_{self.key}"
        return f"{RUN_ID}/{_SLOTS[self.category].value}.{key}"

    @property
    def asset_key(self) -> str:
        """Shared seasonal artwork key used by the reward's equipment."""
        folder = "companions/accessories" if self.category == "pet_accessory" else "gifts"
        return f"{folder}/{self.key}.png"

    @property
    def preview_key(self) -> str:
        """Standalone prize art shown when opening the gift."""
        return f"gifts/{self.key}.png"


GIFT_REWARDS = (
    GiftReward("music_box", "decor"),
    GiftReward("snow_lantern", "decor"),
    GiftReward("toy_train", "decor"),
    GiftReward("paper_crane", "decor"),
    GiftReward("scarf", "pet_accessory"),
    GiftReward("bell", "pet_accessory"),
    GiftReward("earmuffs", "pet_accessory"),
    GiftReward("star", "pet_accessory"),
    GiftReward("nani_postcard", "postcard"),
    GiftReward("hina_postcard", "postcard"),
    GiftReward("rei_postcard", "postcard"),
    GiftReward("souta_postcard", "postcard"),
    GiftReward("ribbon", "flair"),
    GiftReward("candy", "flair"),
    GiftReward("surprise", "reaction"),
    GiftReward("gratitude", "reaction"),
)


def gift_items() -> tuple[Item, ...]:
    """Return New Year run inventory entries for the permanent gift pool."""
    return tuple(
        Item(
            reward.item_id.split("/", 1)[1],
            _SLOTS[reward.category],
            _LOOKS.get(reward.key, reward.asset_key),
            {lang: t(f"gifts.prize.{reward.key}", lang) for lang in ("EN", "RU")},
            frozenset({ItemSource.GIFT}),
        )
        for reward in GIFT_REWARDS
    )


@dataclass(frozen=True)
class GiftPrize:
    """The saved outcome, with a serial for an exhausted-pool souvenir."""

    key: str
    serial: int | None = None


def gift_milestones(participations: int) -> tuple[int, ...]:
    """Return all envelope thresholds earned by a participant."""
    return tuple(threshold for threshold in GIFT_THRESHOLDS if threshold <= participations)


def pick_prize(
    owned: frozenset[str],
    status: SeasonStatus,
    choose: Callable[[tuple[GiftReward, ...]], GiftReward] = random.choice,
) -> GiftPrize:
    """Draw uniformly among unowned collectibles, then use the lifecycle fallback."""
    available = tuple(reward for reward in GIFT_REWARDS if reward.key not in owned)
    if available:
        return GiftPrize(choose(available).key)
    return GiftPrize("coins" if status == SeasonStatus.ACTIVE else "ornament")
