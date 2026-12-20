"""Registry checks for item IDs and display names."""

import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nani_pix_bot.seasons.definition import SeasonRun

_LOCAL_KEY = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)*")


def problems(run: "SeasonRun") -> list[str]:
    """Return duplicate IDs, malformed slot keys and missing translations."""
    found = [
        f"item {key!r} appears twice"
        for key, count in Counter(item.key for item in run.items).items()
        if count > 1
    ]
    for item in run.items:
        prefix, _, suffix = item.key.partition(".")
        if prefix != item.slot.value or not _LOCAL_KEY.fullmatch(suffix):
            found.append(f"item {item.key!r} has an invalid key for {item.slot.value}")
        if not all(item.names.get(lang, "").strip() for lang in ("EN", "RU")):
            found.append(f"item {item.key!r} needs EN and RU names")
    return found
