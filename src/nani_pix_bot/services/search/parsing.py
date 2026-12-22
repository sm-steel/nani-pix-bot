"""Entry-level guards shared by all four search providers.

`rest.py` closed the *container* door (issue #75): a malformed
container — not JSON, or the wrongly-shaped array/object — becomes a
`RuntimeError`. This module closes the door one level in — the
container is well-formed, but an **entry inside it** isn't shaped the
way that provider's `_parse_*` function indexes it (a missing `id`, a
`title` that arrived as a bare string, an array of scalars where
objects belong). Unguarded, that raised a
`KeyError`/`AttributeError`/`TypeError` that escaped to
`app._error_handler` and left the starter on a SETUP row with a dead
keyboard and no reply (issue #83).

It lives here rather than in `rest.py` because `anilist.py` needs it
too and deliberately doesn't import `rest.py` (see that module's
docstring) — parsing is the one thing all four providers genuinely do
the same way.

**An unusable entry is skipped, not raised on.** One malformed entry
out of five shouldn't cost the starter all five buttons for a false
"service is down" message. When every entry is unusable the skip
yields an empty list, which the pickers already render as "nothing
found". The single-entry (by-id) path skips the same way into `None`,
rendered the same as a 404.

The container itself keeps `rest.py`'s answer and still raises
`RuntimeError` (caught by `SEARCH_SERVICE_ERRORS`): a `data`/`media`/
`results` key holding a number instead of an array is wholly unusable,
so there is no partial result to salvage.

The guard's boundary is the parse function's `return` — it protects
*reading* a field, not the value read. A field handed back unvalidated
(an `id` that was JSON `null`, an `episode_count` that arrived as
`"3"`, a bare-string `synonyms`) is outside it and blows up later at
whatever consumes it. That's what `require_int`, `optional_str` and
`optional_str_list` below are for, and why parse functions validate
before returning rather than trusting the try/except around them.

**A malformed field skips the whole entry, exactly as a malformed id
does** — it does not keep the usable half and drop the bad field.
Dropping just a bad title leaves it `None`, which `match_candidates`
turns into an empty candidate list: not merely badly labelled but
unwinnable by construction, and indistinguishable from a working game
until a round is wasted on it (a well-typed entry that's *legitimately*
all-null is a separate case — issue #89, closed below by
`has_answer_key`). Dropping a bad synonym list is worse, since that
field is the answer key: a game silently missing the answers a player
would actually type. And keeping-the-good-half needs a second recovery
mechanism running alongside the raise-and-skip every other malformation
uses — the exact duplication `require_int` refused to grow — while the
parse function has no way to know which field the picker will end up
displaying, so "is this entry still usable?" isn't even answerable
here. So the rule stays the one issue #83 set: an entry this codebase
can't read in full is an entry it skips, whichever field made it
unreadable.

Skips are logged at WARNING per `CLAUDE.md`'s table: a third party
sending an entry we can't use is a recoverable anomaly, not something
broken in this codebase (ERROR would overstate it, DEBUG would hide a
provider quietly changing its schema on us).

**`has_answer_key` (below) closes issue #89:** a well-typed entry whose
title fields are all null/absent/empty is not malformed — every helper
above correctly lets it through — but staging it hands
`match_candidates()` (`services/game/state.py`) an empty list, unwinnable
by construction the same way a dropped-field entry is. So it gets the
same treatment: the parse function returns None and
`parse_entry`/`parse_entries` drop it, quietly, the same as any other
"this entry isn't wanted" decision — see `parse_entry`'s docstring.
"""

from collections.abc import Callable, Iterable
from typing import Any, TypeVar

from loguru import logger

_T = TypeVar("_T")

# Every way a third-party entry can fail to be shaped the way a
# `_parse_*` function indexes it: a missing key (`raw["id"]`), a nested
# object that arrived as a scalar (`raw["title"].get(...)`), or a
# subscript of something not subscriptable. Deliberately all three and
# not just `KeyError` — a null/scalar one level down is the same class
# of third-party malformation as a missing key at the top, and guarding
# only the top would be the half-fix pattern this milestone has already
# flagged once.
_MALFORMED_ENTRY_ERRORS = (KeyError, TypeError, AttributeError)


def parse_entry(api_name: str, entry: Any, parse: Callable[[Any], _T | None]) -> _T | None:
    """Run `parse` over one third-party entry, or None if it can't be
    parsed. See the module docstring for why unusable means skipped.

    `parse` returning None is *not* a malformation and isn't logged
    here: that's the parse function's own judgement that the entry isn't
    wanted (a specials season, a screenshot with no path), and it logs
    for itself if that's worth saying."""
    # The parse function's name, not just the provider's: four providers
    # with two or three parsers each otherwise produce indistinguishable
    # warnings, and telling a payload bug from a bug in a `_parse_*`
    # function is most of what these lines are for.
    parser = getattr(parse, "__name__", repr(parse))
    if not isinstance(entry, dict):
        logger.warning(
            "{api} sent a {entry_type} where an entry object belongs, skipping it in {parser}: "
            "{entry!r}",
            api=api_name,
            entry_type=type(entry).__name__,
            parser=parser,
            entry=entry,
        )
        return None
    try:
        return parse(entry)
    except _MALFORMED_ENTRY_ERRORS as exc:
        logger.warning(
            "{api} sent an entry {parser} can't read ({error!r}): {entry!r}",
            api=api_name,
            parser=parser,
            error=exc,
            entry=entry,
        )
        return None


def parse_entries(api_name: str, container: Any, parse: Callable[[Any], _T | None]) -> list[_T]:
    """Run `parse` over every entry in a third-party array, dropping the
    ones that can't be parsed.

    `container` is typed `Any` because it comes straight out of a
    provider payload — callers hand over `data.get("data") or []` and
    friends, and the key being present-but-a-number is exactly the case
    this checks for."""
    if not isinstance(container, list):
        msg = (
            f"{api_name} sent a {type(container).__name__} where an array of "
            f"entries belongs, expected an array"
        )
        logger.error(msg)
        raise RuntimeError(msg)
    parsed: Iterable[_T | None] = (parse_entry(api_name, entry, parse) for entry in container)
    return [result for result in parsed if result is not None]


def require_int(raw: dict, key: str) -> int:
    """`raw[key]`, but only if it really is an integer.

    The guard above ends at the parse function's `return`: it protects the
    *reading* of a field, not the value read. `raw["id"]` succeeds perfectly
    well when the value is JSON `null` or a string, and the result then
    carries `id=None` all the way to a `..._pick:None` callback button that
    cannot work — the null-shaped twin of the missing-key case, and the same
    lesson `rest.get_json` learned about `null` sailing through a guard built
    for the other shape of "absent".

    Raising rather than returning None is the point: a `TypeError` here is
    caught by `parse_entry` and becomes the same WARNING-and-skip every other
    malformation gets, instead of a second mechanism doing the same job
    differently. A missing key stays a `KeyError` for the same reason — so a
    caller whose field is genuinely optional guards with an
    `if raw.get(key) is None: return <default>` ahead of the call rather than
    asking this function for a default (see `tmdb._parse_season`, which does
    exactly that for both of its fields), keeping "absent, that's fine" and
    "present but unusable" as two visibly different answers.

    `bool` is excluded explicitly because it is an `int` subclass in Python,
    but `str(True)` is `"True"` — the same broken button by a subtler route."""
    value = raw[key]
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{key!r} is a {type(value).__name__}, expected an integer")
    return value


def optional_str(raw: dict, key: str) -> str | None:
    """`raw[key]` as a string, None when it simply isn't there, and a
    `TypeError` when it is there but isn't one.

    The sibling of `require_int` for every field a `_parse_*` function hands
    back as `str | None` — the four providers' title variants, and the
    screenshot/still paths they interpolate into an image URL. Those all
    reached a consumer that raises: a non-string title detonates at
    `", ".join(...)` in the DM setup preview, and a non-string URL is handed
    to `InputMediaPhoto(media=...)` (issue #86).

    Unlike `require_int` this one *does* carry a default, because unlike an
    id these fields are genuinely optional at every single call site — no
    provider fills in all of them (Shikimori has no `native`, AniList no
    `russian`), so the `if raw.get(key) is None: return <default>` pre-check
    `require_int`'s docstring prescribes would be copied verbatim ahead of a
    dozen calls and say nothing at any of them. The rule behind that
    docstring note is unchanged and still the point: absent and
    present-but-unusable stay two visibly different answers. They're just
    split by which helper you call rather than by a pre-check, which is
    worth doing only when "absent is fine" is the norm for a whole class of
    field rather than a one-off — a field that's optional *here* and
    mandatory elsewhere still gets the pre-check (see `anilist._parse_result`'s
    `year`, which reads `require_int` behind one)."""
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{key!r} is a {type(value).__name__}, expected a string")
    return value


def optional_str_list(raw: dict, key: str) -> list[str]:
    """`raw[key]` as a list of strings, `[]` when it isn't there, and a
    `TypeError` when it is there but isn't one.

    The synonyms field, in other words — and the one member of this family
    whose defect is silent. `{"synonyms": 5}` at least announces itself, at
    `*(game.synonyms or [])` in `services/game/state.py::match_candidates`,
    as a `TypeError` outside anyone's `except`. `{"synonyms": "Frieren"}`
    raises nothing at all: a string is iterable, so it expands into the
    per-character candidates `['F','r','i','e','r','e','n']` and single
    letters quietly become winning guesses. Nothing in the pipeline objects
    — it stores fine in the JSON column, it renders fine in the preview —
    until a player types "e" and wins. That is why the check is
    `isinstance(value, list)` rather than "is it iterable": every wrong
    shape here is wrong, and the iterable one is the dangerous one.

    Members are checked too, not just the container. A list holding one
    integer survives storage exactly as happily and detonates one step
    later, at the same `", ".join(...)` a non-string title does."""
    value = raw.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(f"{key!r} is a {type(value).__name__}, expected an array of strings")
    for item in value:
        if not isinstance(item, str):
            raise TypeError(f"{key!r} holds a {type(item).__name__}, expected an array of strings")
    return value


ClueMetadata = dict[str, int | list[str] | str]


def field_of(raw: object, key: str) -> object:
    """Read an optional field from an object in a catalogue response."""
    return raw.get(key) if isinstance(raw, dict) else None


def entry_names(raw: object, *, kind: str | None = None) -> list[str]:
    """Read names from a catalogue list, optionally filtered by kind."""
    if not isinstance(raw, list):
        return []
    names = []
    for item in raw:
        if not isinstance(item, dict) or (kind is not None and item.get("kind") != kind):
            continue
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def release_year(raw: object) -> int | None:
    """Read a year from an ISO catalogue date."""
    if isinstance(raw, str):
        year, _, _ = raw.partition("-")
        if len(year) == 4 and year.isascii() and year.isdigit():
            return int(year)
    return None


def clue_metadata(
    *, year: object, genres: object, studios: list[str] | None = None
) -> ClueMetadata | None:
    """Collect usable clue fields without making them required for identification."""
    result: ClueMetadata = {}
    if type(year) is int and 1000 <= year <= 9999:
        result["year"] = year
    if isinstance(genres, list):
        names = list(
            dict.fromkeys(name.strip() for name in genres if isinstance(name, str) and name.strip())
        )
        if names:
            result["genres"] = names
    if studios:
        result["studio"] = studios[0].strip()
    return result or None


def has_answer_key(titles: Iterable[str | None], synonyms: list[str]) -> bool:
    """Whether an entry has anything a `/guess` could ever match: at
    least one non-empty title variant, or at least one synonym. See the
    module docstring's note on issue #89 for why this exists — it's a
    judgement about *usability* on an already-well-typed entry, not
    malformation, so it lives here rather than in
    `require_int`/`optional_str`/`optional_str_list` above.

    Deliberately `prioritized_title`-independent: a parse function has
    no `lang` to call it with, and the question here is whether *any*
    variant has content a guess could hit, not which one a button would
    display.

    **Design decision, consistent across all four providers:** an entry
    with no title but *nonempty* synonyms passes — the actual defect
    #89 closes is an empty `match_candidates()` list, and synonyms
    populate that list directly regardless of titles. Skipping such an
    entry anyway would discard a genuinely winnable pick for a display
    nicety, the same over-correction issue #83 already rejected. TMDB
    has no synonyms field (see its module docstring), so for TMDB this
    reduces to "skip when both titles are empty" — not a special case,
    just what the general rule becomes when `synonyms` is always
    `[]`."""
    return any(titles) or any(synonyms)
