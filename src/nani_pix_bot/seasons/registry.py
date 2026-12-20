"""Finds the run modules (seasons spec §1)."""

import importlib
import pkgutil
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib.util import find_spec
from types import MappingProxyType

from nani_pix_bot.models.enums import CosmeticSlot
from nani_pix_bot.seasons.definition import MAX_RUN_ID_LENGTH, Item, SeasonRun, run_problems

RUNS_PACKAGE = "nani_pix_bot.seasons.runs"
_NEW_YEAR_ITEM_PROVIDERS = (
    ("nani_pix_bot.services.seasons.ending_album", "ALBUM_ITEMS"),
    ("nani_pix_bot.seasons.newyear_visuals", "ITEMS"),
    ("nani_pix_bot.seasons.ny27_social_items", "social_items"),
    ("nani_pix_bot.services.ny27_gifts", "gift_items"),
    ("nani_pix_bot.services.ny27_trophies", "trophy_items"),
)


class RunModuleError(RuntimeError):
    """A run module that doesn't declare a usable RUN."""


def discover(package: str) -> dict[str, SeasonRun]:
    root = importlib.import_module(package)
    runs: dict[str, SeasonRun] = {}
    for info in sorted(pkgutil.iter_modules(root.__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{package}.{info.name}")
        run = getattr(module, "RUN", None)
        if not isinstance(run, SeasonRun):
            msg = f"{module.__name__} has no RUN = SeasonRun(...)"
            raise RunModuleError(msg)
        if run.run_id != info.name:
            msg = f"{module.__name__}: run_id {run.run_id!r} must equal the module name"
            raise RunModuleError(msg)
        if len(run.run_id) > MAX_RUN_ID_LENGTH:
            msg = f"{module.__name__}: run_id must be at most {MAX_RUN_ID_LENGTH} characters"
            raise RunModuleError(msg)
        problems = run_problems(run)
        if problems:
            msg = f"{module.__name__}: invalid season run: " + "; ".join(problems)
            raise RunModuleError(msg)
        runs[run.run_id] = run
    return runs


@cache
def all_runs() -> Mapping[str, SeasonRun]:
    return MappingProxyType(discover(RUNS_PACKAGE))


def get(run_id: str) -> SeasonRun | None:
    return all_runs().get(run_id)


@dataclass(frozen=True)
class ResolvedItem:
    item_id: str
    run: SeasonRun
    item: Item


def _new_year_items() -> tuple[Item, ...]:
    items = []
    for module_name, provider in _NEW_YEAR_ITEM_PROVIDERS:
        if find_spec(module_name) is not None:
            catalog = getattr(importlib.import_module(module_name), provider)
            items.extend(catalog() if callable(catalog) else catalog)
    if find_spec("nani_pix_bot.services.rooms") is not None:
        rooms = importlib.import_module("nani_pix_bot.services.rooms.catalogue")
        items.extend(rooms.inventory_items(CosmeticSlot("room_furniture")))
    return tuple(items)


@cache
def all_items() -> Mapping[str, ResolvedItem]:
    found = {}
    for run in all_runs().values():
        for item in run.items:
            item_id = f"{run.run_id}/{item.key}"
            found[item_id] = ResolvedItem(item_id, run, item)
        if run.run_id == "newyear_1":
            for item in _new_year_items():
                item_id = f"{run.run_id}/{item.key}"
                found.setdefault(item_id, ResolvedItem(item_id, run, item))
    return MappingProxyType(found)


def item(item_id: str) -> ResolvedItem | None:
    return all_items().get(item_id)
