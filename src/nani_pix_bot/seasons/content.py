"""Declarative content references for a season run."""

import re
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING

from nani_pix_bot.models.enums import ItemSource

if TYPE_CHECKING:
    from nani_pix_bot.seasons.definition import SeasonRun

_KEY = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}")
_ASSET = re.compile(r"(?:[a-z0-9][a-z0-9_-]*/)*[a-z0-9][a-z0-9_-]*\.[a-z0-9]+")
_FEATURE_SOURCES = frozenset(
    {
        ItemSource.STORY,
        ItemSource.ALBUM,
        ItemSource.GIFT,
        ItemSource.FRIENDSHIP,
        ItemSource.TROPHY,
        ItemSource.BOND,
    }
)


@dataclass(frozen=True)
class ContentEntry:
    """Localized content identified by a stable key and optional asset path."""

    key: str
    names: Mapping[str, str]
    asset: str | None = None


@dataclass(frozen=True)
class ContentMilestone:
    """Unlock one entry at a natural game count."""

    games: int
    key: str


@dataclass(frozen=True)
class WeightedContent:
    """One positive-weight entry in a drop pool."""

    key: str
    weight: int


@dataclass(frozen=True)
class RunContent:
    """Optional catalogue and reward references within one run."""

    entries: tuple[ContentEntry, ...]
    milestones: tuple[ContentMilestone, ...] = ()
    drops: Mapping[str, tuple[WeightedContent, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    rewards: Mapping[str, tuple[str, ...]] = field(default_factory=lambda: MappingProxyType({}))


def _references(label: str, keys: Sequence[str], known: Set[str]) -> list[str]:
    found = [f"{label}: unknown key {key!r}" for key in sorted(set(keys) - known)]
    if len(keys) != len(set(keys)):
        found.append(f"{label}: duplicate keys")
    return found


def _entry_problems(entry: ContentEntry) -> list[str]:
    label = f"content entry {entry.key!r}"
    found = []
    if not _KEY.fullmatch(entry.key):
        found.append(f"{label}: invalid key")
    if set(entry.names) != {"EN", "RU"} or not all(text.strip() for text in entry.names.values()):
        found.append(f"{label}: expected non-empty en and ru names")
    if entry.asset is not None and not _ASSET.fullmatch(entry.asset):
        found.append(f"{label}: invalid asset path {entry.asset!r}")
    return found


def problems(content: RunContent, items: Set[str]) -> list[str]:
    """Validate catalogue definitions and references within the run."""
    keys = {entry.key for entry in content.entries}
    found = [p for entry in content.entries for p in _entry_problems(entry)]
    if len(keys) != len(content.entries):
        found.append("content entries: duplicate keys")
    thresholds = [milestone.games for milestone in content.milestones]
    if thresholds and (thresholds[0] != 0 or thresholds != sorted(set(thresholds))):
        found.append("content milestones: expected strictly increasing thresholds from zero")
    found.extend(_references("content milestones", [m.key for m in content.milestones], keys))
    for pool, entries in content.drops.items():
        label = f"content drop {pool!r}"
        if not _KEY.fullmatch(pool) or not entries or any(entry.weight <= 0 for entry in entries):
            found.append(f"{label}: expected a valid key and positive weights")
        found.extend(_references(label, [entry.key for entry in entries], keys))
    found.extend(_references("content reward sources", list(content.rewards), keys))
    reward_items = [item for rewards in content.rewards.values() for item in rewards]
    return found + _references("content rewards", reward_items, items)


def catalogue_limit(content: RunContent | None, legacy: int, extended: int) -> int:
    """Use the larger catalogue capacity for runs with feature content."""
    return legacy if content is None else extended


def objective_limit(run: "SeasonRun", legacy: int, extended: int) -> int:
    """Use the larger capacity for content catalogues and snapshot objectives."""
    return extended if run.uses_snapshot_goals else catalogue_limit(run.content, legacy, extended)


def run_content_problems(run: "SeasonRun", pass_keys: set[str]) -> list[str]:
    """Check feature content and the item's declared acquisition paths."""
    from nani_pix_bot.seasons.definition import RewardKind

    if run.content is None:
        return []
    items = {item.key: item for item in run.items}
    found = problems(run.content, set(items))
    sources = (
        (pass_keys, frozenset({ItemSource.TIER})),
        ({o.item_key for o in run.shop if o.kind is RewardKind.ITEM}, frozenset({ItemSource.SHOP})),
        ({key for rewards in run.content.rewards.values() for key in rewards}, _FEATURE_SOURCES),
    )
    for keys, allowed in sources:
        for key in sorted(keys & items.keys()):
            if items[key].grant_sources.isdisjoint(allowed):
                found.append(f"item {key!r}: acquisition path does not match its declared sources")
    return found
