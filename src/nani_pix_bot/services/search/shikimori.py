"""Shikimori search — the Russian-community alternative to AniList,
called once per game at setup time, same as this package's anilist.py. See
MECHANICS.md's "Starting a game" section.

Talks to Shikimori's GraphQL API rather than its REST API (issue #104).
REST's detail endpoint (`/api/animes/:id`) returned `"english": [None]`
for a title with no recorded English name — a list *containing* a null,
not an absent field — which `parsing.optional_str_list` raised a
TypeError on, which `parsing.parse_entry` then turned into a silent skip
indistinguishable from a genuine 404 (issue #103): a starter picking a
valid search result got told "Couldn't find that anymore." GraphQL's
equivalent field, `Anime.english`, is a plain nullable `String` scalar —
that bug shape cannot occur here, so the fix is the migration itself
rather than a patch to the REST parsing.

Shikimori's `animes(search: ...)` query is deliberately light — no
`synonyms`/`english` — so a picked result is always re-fetched by id via
`animes(ids: ...)` for the full title/synonym set. This mirrors the
restart-resilient by-id re-fetch issue #11 already established for
AniList, except here it's forced by Shikimori's own schema shape rather
than a design choice.

`synonyms`' item-level nullability (the same null-in-a-list shape
REST's `english` bug had) couldn't be confirmed via GraphQL
introspection — the live API caps query depth at 5, one hop short of
inspecting a list field's inner item type. Empirically checked instead:
53 real anime entries sampled across a wide id range (including 817 and
1790, the original issue #103 repro titles) via live queries against
`shikimori.io/api/graphql`. Every `synonyms` value observed was either
`[]` or a list of real strings, never a list containing a null. No code
change was needed either way — `parsing.optional_str_list` already
raises (and `parse_entry` already skips) on a null member, the same as
for every other provider's list fields — this note just records that
the shape was actually checked, not assumed.
"""

import sys
from dataclasses import dataclass

import httpx
from loguru import logger

from nani_pix_bot.models.enums import Provider
from nani_pix_bot.services import matching
from nani_pix_bot.services.search import cache, graphql, parsing
from nani_pix_bot.services.search.base import ScreenshotModule
from nani_pix_bot.services.search.tags import AnimeTag

SHIKIMORI_GRAPHQL_URL = "https://shikimori.io/api/graphql"
SEARCH_RESULT_LIMIT = 5
# How many results search() actually requests before re-ranking them
# locally and keeping the top `limit` — Shikimori's own ordering is poor
# on punctuated titles (issue #199: for "K-On" it ranks every K-On entry
# 17th-23rd, below unrelated titles), but the right entries are almost
# always somewhere on a page this wide. The search query only asks for
# id/name/russian, so a wider page costs little.
SEARCH_FETCH_LIMIT = 50
# A fixed cap on how many screenshots are ever fetched/cached per anime
# — not a per-call parameter, so the cache key never needs to encode it
# (some titles have 30+ screenshots; the gallery UI (ticket 7) does its
# own client-side pagination/slicing of whatever this returns).
SCREENSHOT_FETCH_LIMIT = 20
# A floor on Shikimori's own score field, applied only to the random
# pick (services/game/autostart.py) — biases toward anime popular/rated
# enough to plausibly have screenshots on Shikimori/Tenrai/TMDB, and
# toward titles players are more likely to recognize. Not applied to
# search()/get_by_id(), which answer a starter's own explicit query and
# should never silently hide a low-scored title they typed themselves.
RANDOM_PICK_MIN_SCORE = 7
# A floor on the sum of Shikimori users who have this anime as
# completed or currently rewatching it (statusesStats), applied only
# to the random pick alongside RANDOM_PICK_MIN_SCORE — biases away
# from anime almost nobody has actually watched, even if its score
# happens to be high from a handful of raters. Tune here if it feels
# wrong in practice.
RANDOM_PICK_MIN_WATCHED = 500
# Only these Shikimori `kind`s may be a random pick (issue #247): a special,
# OVA, ONA or recap often reuses its parent show's footage, so its
# screenshots look like the parent and a guess of the parent's title is
# judged wrong. Live-verified 2026-10-06 that `animes(kind: "tv,movie")`
# accepts a comma-separated list and returns only those kinds.
RANDOM_PICK_KINDS: tuple[str, ...] = ("tv", "movie")

# Shikimori asks API consumers to identify themselves with a descriptive
# User-Agent rather than a Referer (unlike AniList) — see the project's
# Shikimori research spike. Confirmed still required against the
# GraphQL endpoint, same as it was against REST.
_REQUEST_HEADERS = {"User-Agent": "nani-pix-bot (github.com/sm-steel/nani-pix-bot)"}

_API_NAME = Provider.SHIKIMORI.display_name

# This module's identity for graphql.py's shared request/error-handling
# plumbing (see graphql.py — anilist.py was its first caller; this is
# its second, issue #104).
_API = graphql.GraphQLApi(name=_API_NAME, url=SHIKIMORI_GRAPHQL_URL, headers=_REQUEST_HEADERS)

_SEARCH_QUERY = """
query ($search: String, $limit: Int) {
  animes(search: $search, limit: $limit, censored: true) {
    id
    name
    russian
  }
}
"""

_DETAIL_QUERY = """
query ($ids: String) {
  animes(ids: $ids) {
    id
    name
    russian
    english
    synonyms
    airedOn { year }
    genres { name kind }
    studios { name }
  }
}
"""

_SCREENSHOTS_QUERY = """
query ($ids: String) {
  animes(ids: $ids) {
    screenshots {
      originalUrl
    }
  }
}
"""

_RANDOM_QUERY = """
query ($minScore: Int, $kind: AnimeKindString, $genre: String) {
  animes(order: random, limit: 1, score: $minScore, censored: true, kind: $kind, genre: $genre) {
    id
    name
    russian
    english
    synonyms
    airedOn { year }
    genres { name kind }
    studios { name }
    statusesStats {
      status
      count
    }
  }
}
"""


@dataclass(frozen=True)
class ShikimoriResult:
    shikimori_id: int
    title_romaji: str | None
    title_english: str | None
    title_russian: str | None
    synonyms: list[str]
    clue_metadata: parsing.ClueMetadata | None = None


@cache.cached()
async def search(
    client: httpx.AsyncClient, query: str, *, limit: int = SEARCH_RESULT_LIMIT
) -> list[ShikimoriResult]:
    """Search Shikimori anime titles matching `query`. The search query
    doesn't request synonyms/english — those are filled in by get_by_id
    once a result is picked. Cached briefly (see cache.py) so a starter
    repeating the same query doesn't re-hit the API each time.

    Always requests SEARCH_FETCH_LIMIT results, re-ranks them by title
    similarity to `query` (`matching.rank_by_similarity`) and returns
    the top `limit` — see SEARCH_FETCH_LIMIT. `censored: true` drops
    explicit (`rx`-rated) titles, which a page this wide would otherwise
    let into the picker; verified live that it drops exactly those and
    keeps `r`/`r_plus`. Same filter as random_anime(): every pick ends
    up in the shared group topic either way."""
    variables = {"search": query, "limit": SEARCH_FETCH_LIMIT}
    data = await graphql.request(_API, client, query=_SEARCH_QUERY, variables=variables)
    # `animes` is a list directly — unlike AniList's `Page`, Shikimori's
    # schema has no wrapper object here, so there's no nested container
    # for graphql.require_object to validate; parse_entries below already
    # guards the list shape itself (and raises RuntimeError if it isn't
    # one), the same guard REST's `expect=list` used to provide.
    page = parsing.parse_entries(_API_NAME, data.get("animes"), _parse_search_result)
    results = matching.rank_by_similarity(
        query, page, lambda result: (result.title_romaji, result.title_russian)
    )[:limit]
    logger.debug(
        "Shikimori search {query!r} returned {count} result(s), kept top {kept} "
        "after re-ranking: {ids}",
        query=query,
        count=len(page),
        kept=len(results),
        ids=[result.shikimori_id for result in results],
    )
    return results


@cache.cached()
async def get_by_id(client: httpx.AsyncClient, shikimori_id: int) -> ShikimoriResult | None:
    """Re-fetch a single anime by id — used when the starter taps a
    Shikimori-picker button. See module docstring: this is the only call
    that returns synonyms/english. Not a restart-resilience concern
    (issue #11) to cache this briefly — the cache (see cache.py) is a
    short-lived, in-process-only performance optimization, wiped on
    every restart same as everything else in it, unlike the DB-derived
    setup-flow state issue #11 is actually about.

    Shikimori has no singular by-id query field — `animes(ids: ...)` is
    plural even for one id, confirmed live to answer an unknown id with
    an empty list (`{"data": {"animes": []}}`), HTTP 200, no `errors`.
    That's the actual not-found contract here, replacing REST's 404
    status this used to catch via `rest.fetch_by_id`.

    `data.get("animes")` goes through `parsing.parse_entries` before
    anything indexes it, same as `search()` — deliberately, not an
    oversight: a malformed (non-list) `animes` here now raises
    `RuntimeError` ("service is down") instead of silently returning
    `None` ("pick is gone"). An API malfunction being reported as an
    outage rather than as a vanished search result is the correct
    direction — the opposite is exactly the issue #103 failure mode this
    migration exists to eliminate."""
    variables = {"ids": str(shikimori_id)}
    data = await graphql.request(_API, client, query=_DETAIL_QUERY, variables=variables)
    entry = _single_anime(data)
    if entry is None:
        logger.debug("Shikimori id {shikimori_id} no longer found", shikimori_id=shikimori_id)
        return None
    return parsing.parse_entry(_API_NAME, entry, _parse_detail_result)


async def random_anime(
    client: httpx.AsyncClient, *, genre_id: int | None = None
) -> ShikimoriResult | None:
    """One anime, uniformly at random via Shikimori's own `order: random`
    (confirmed against the published GraphQL schema — also has
    `ranked_random`), filtered to `score >= RANDOM_PICK_MIN_SCORE` and
    `censored: true` (excludes hentai/yaoi/yuri) since this feeds a
    shared group topic — see services/game/autostart.py, the sole
    caller. Also restricted to `RANDOM_PICK_KINDS` (tv, movie) server-side.
    Reuses the full-detail query shape (title/english/russian/
    synonyms) directly, unlike search()'s light query, since there's no
    picker to show — this is the only pick that will ever be shown.

    Also filtered to `watched >= RANDOM_PICK_MIN_WATCHED` (sum of
    completed + rewatching status counts) to avoid anime almost nobody
    has actually watched.

    Returning None here (score/watched-floor rejection, or Shikimori
    itself returning nothing) does NOT retry within Shikimori — this
    function makes exactly one request per call, full stop. The sole
    caller, `services/game/autostart.py::_pick_random_anime`, is what
    falls through to Tenrai's `/random/anime` within the *same*
    autostart attempt when this returns None. Tenrai's fallback applies
    its own popularity floor (`tenrai.RANDOM_PICK_MIN_MEMBERS`, a
    members-count floor rather than this function's watched-count one —
    see tenrai.py's module for why the two aren't a like-for-like
    number), which closes the specific gap issue #165 originally tracked
    against Jikan's old, unfiltered fallback:
    https://github.com/sm-steel/nani-pix-bot/issues/165.

    `genre_id` restricts the pick to one Shikimori genre/theme (a season
    gate's tag). Exactly one id: Shikimori ANDs several ids together, so a
    comma-list would match almost nothing (seasons spec §5, P0).

    Deliberately NOT `@cache.cached()` — see test_random_anime_is_not_cached_across_calls."""
    variables: dict[str, str | int] = {
        "minScore": RANDOM_PICK_MIN_SCORE,
        "kind": ",".join(RANDOM_PICK_KINDS),
    }
    if genre_id is not None:
        variables["genre"] = str(genre_id)
    data = await graphql.request(_API, client, query=_RANDOM_QUERY, variables=variables)
    entry = _single_anime(data)
    if entry is None:
        logger.debug("Shikimori random pick returned nothing (genre {genre_id})", genre_id=genre_id)
        return None
    parsed = parsing.parse_entry(_API_NAME, entry, _parse_detail_result)
    if parsed is None:
        return None
    watched = _watched_count(entry)
    if watched < RANDOM_PICK_MIN_WATCHED:
        logger.debug(
            "Shikimori id {shikimori_id} has only {watched} watched (below floor {floor}), "
            "rejecting",
            shikimori_id=parsed.shikimori_id,
            watched=watched,
            floor=RANDOM_PICK_MIN_WATCHED,
        )
        return None
    return parsed


@cache.cached()
async def screenshots(client: httpx.AsyncClient, shikimori_id: int) -> list[str]:
    """Real in-episode screenshots (not promotional art) for a
    Shikimori-identified anime — used by the screenshot-picker gallery.
    Cached (see cache.py) so repeatedly tapping "More screenshots" for
    the same anime re-slices the same cached list instead of re-hitting
    the API every time — pagination/slicing for display is the caller's
    job, not this function's.

    `data.get("animes")` goes through `_single_anime` (the same
    `parsing.parse_entries` guard `search()` and `get_by_id` use) before
    anything indexes it — deliberately, not an oversight: see
    `get_by_id`'s docstring for why a malformed `animes` here raising
    `RuntimeError` rather than yielding an empty screenshot list is the
    correct direction (issue #103)."""
    variables = {"ids": str(shikimori_id)}
    data = await graphql.request(_API, client, query=_SCREENSHOTS_QUERY, variables=variables)
    entry = _single_anime(data)
    entries = (entry.get("screenshots") or []) if entry else []
    # Through `parse_entries` rather than an inline comprehension:
    # `entry.get("originalUrl")` on a scalar is an AttributeError, and
    # this endpoint's entries are third-party data exactly like the
    # search endpoint's (issue #83).
    urls = parsing.parse_entries(_API_NAME, entries, _parse_screenshot_url)[:SCREENSHOT_FETCH_LIMIT]
    logger.debug(
        "Shikimori id {shikimori_id} has {count} screenshot(s) available",
        shikimori_id=shikimori_id,
        count=len(entries),
    )
    return urls


# Provider.search_module/screenshot_module's value for Provider.SHIKIMORI
# — see services/search/base.py's module docstring. random_anime() above
# is a direct-import-only helper (services/game/autostart.py), not part
# of this.
service = ScreenshotModule(sys.modules[__name__])


_TAGS_QUERY = """
query ($ids: String) {
  animes(ids: $ids, limit: 1) {
    id
    genres { id name kind }
  }
}
"""


async def get_tags(client: httpx.AsyncClient, mal_id: int) -> list[AnimeTag] | None:
    """Fallback for tenrai.get_tags (seasons spec §5). Shikimori's genre ids
    aren't MAL's for every tag, so mal_id is left None (matched by name)."""
    data = await graphql.request(_API, client, query=_TAGS_QUERY, variables={"ids": str(mal_id)})
    entry = _single_anime(data)
    if entry is None:
        return None
    return [
        AnimeTag(g["kind"], g["name"], None)
        for g in entry.get("genres") or []
        if isinstance(g, dict) and isinstance(g.get("kind"), str) and isinstance(g.get("name"), str)
    ]


def _single_anime(data: dict) -> dict | None:
    """The one `Anime` entry a by-id/screenshots query's `animes` list
    should hold, or None if the id wasn't found (an empty list) or the
    single entry couldn't be read (a non-dict scalar — `parse_entries`
    already logged why).

    Routes `data.get("animes")` through the same `parsing.parse_entries`
    guard `search()` already uses, rather than indexing it directly —
    without this, a truthy non-list `animes` (a dict, a number, a
    malformed string) would reach `[0]`/`.get(...)` unguarded and raise
    a `KeyError`/`TypeError`/`AttributeError` that escapes
    `SEARCH_SERVICE_ERRORS` entirely (issue #83, reintroduced for this
    call shape). The identity parse function is deliberate: this helper
    only validates the *container*, exactly one level of guard — each
    caller still runs its own `_parse_*` over the single entry
    afterwards."""
    entries = parsing.parse_entries(_API_NAME, data.get("animes"), lambda raw: raw)
    return entries[0] if entries else None


def _parse_shikimori_id(raw: dict) -> int:
    """`raw["id"]` as an int, from Shikimori's GraphQL `Anime.id`.

    Confirmed live: Shikimori's `id` is a GraphQL `ID` scalar, which this
    API serializes as a numeric *string* (`"id": "52991"`) in both
    `animes(search: ...)` and `animes(ids: ...)` responses — unlike
    AniList's `Media.id`, a genuine `Int!` that `parsing.require_int`
    (built for that shape) reads directly. Reusing `require_int` here
    unmodified would reject every single entry. This is a small
    Shikimori-specific sibling instead of a change to that shared
    helper, which stays exactly as-is for the providers whose ids really
    are JSON integers already.

    `ShikimoriResult.shikimori_id` stays an `int` regardless — unchanged
    public interface — so the string is converted here, at the one point
    that already validates every other field, rather than by a caller
    downstream that would have to re-learn this quirk. Anything that
    isn't an ASCII digit-only string (missing, null, a float, a bool, an
    array, an object, a non-numeric string, or a non-ASCII "digit" like
    a superscript that `str.isdigit()` accepts but `int()` can't parse)
    raises `TypeError`, which `parse_entry` turns into the same
    WARNING-and-skip as every other malformed id (issue #83)."""
    value = raw["id"]
    # `isascii()` alongside `isdigit()`, not instead of it: `str.isdigit()`
    # returns True for some non-ASCII digit characters `int()` can't
    # actually parse (e.g. "²".isdigit() is True but int("²")
    # raises ValueError, which isn't in parsing._MALFORMED_ENTRY_ERRORS and
    # would escape uncaught). Requiring isascii() too guarantees int(value)
    # succeeds for anything that passes this check.
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise TypeError(f"'id' is {value!r}, expected a numeric string")
    return int(value)


def _parse_screenshot_url(raw: dict) -> str | None:
    """None for a screenshot with no usable URL — a decision, not a
    malformation, so `parse_entries` drops it without a warning (the
    same way tenrai.py's `_picture_url` does). A URL that *is* there but
    isn't a string still warns (issue #86). Unlike REST's `original`
    field, GraphQL's `originalUrl` is confirmed live to already be
    absolute, so there's no more `SHIKIMORI_HOST` prefixing to do."""
    url = parsing.optional_str(raw, "originalUrl")
    return url or None


def _watched_count(raw: dict) -> int:
    """Sum of `completed` + `rewatching` counts from `raw["statusesStats"]`
    — the two statuses that mean "has actually watched this," as
    opposed to `planned`/`watching`/`on_hold`/`dropped`. Malformed
    individual entries are dropped with a WARNING via
    `parsing.parse_entries`, the same per-entry handling `screenshots()`
    gives its own list field.

    A missing or non-list `statusesStats` itself (should not happen per
    the schema, but this API's shape has surprised this codebase before
    — see module docstring) is handled differently from `screenshots()`,
    though, not "the same": `screenshots()` routes a non-list value into
    `parsing.parse_entries`, which raises `RuntimeError` ("service is
    down"). This function instead logs a WARNING and returns 0 ("treat
    as 0 watched"), which naturally fails the floor rather than raising
    — a conscious departure, since a random pick quietly falling
    through to Tenrai (see `random_anime()`'s docstring) is a better
    failure mode here than aborting the whole autostart attempt on a
    schema surprise in a field this function alone depends on."""

    def parse_one_status_entry(entry: dict) -> int | None:
        """Extract count from one statusesStats entry if it's completed or
        rewatching; return None (skip) for other statuses or malformed entries."""
        status = parsing.optional_str(entry, "status")
        if status not in ("completed", "rewatching"):
            return None
        return parsing.require_int(entry, "count")

    entries = raw.get("statusesStats")
    if not isinstance(entries, list):
        logger.warning(
            "Shikimori id {shikimori_id} sent a {entry_type} for statusesStats, expected an array"
            " — treating watched count as 0: {entries!r}",
            shikimori_id=raw.get("id"),
            entry_type=type(entries).__name__,
            entries=entries,
        )
        return 0
    counts = parsing.parse_entries(_API_NAME, entries, parse_one_status_entry)
    return sum(counts)


def _parse_search_result(raw: dict) -> ShikimoriResult | None:
    """Returns None (skipped quietly, same as any other "not wanted"
    decision) when both `name` and `russian` are empty — see
    `parsing.has_answer_key` (issue #89).

    The search query never asks Shikimori for `english`/`synonyms` (see
    module docstring), so this check can only judge the two title
    variants search actually has — it can't see a synonym or an English
    title that get_by_id might later fetch. In the extremely degenerate
    case of a real anime with both `name` and `russian` null but
    `english` or `synonyms` populated, this drops its picker button a
    step earlier than get_by_id would have. That's a defensible
    tradeoff, not a reopening of issue #89: the bug that issue closes
    (an unwinnable *staged* game) is fully closed by
    `_parse_detail_result` below, the only function whose output ever
    reaches `stage_result()` (see `services/game/state.py`). This
    function only decides whether a "?" button with nothing behind it —
    as far as the light search query can tell — is worth showing at
    all."""
    shikimori_id = _parse_shikimori_id(raw)
    title_romaji = parsing.optional_str(raw, "name")
    title_russian = parsing.optional_str(raw, "russian")
    if not parsing.has_answer_key((title_romaji, title_russian), []):
        logger.debug(
            "Shikimori id {shikimori_id} has no title in name/russian, skipping",
            shikimori_id=shikimori_id,
        )
        return None
    return ShikimoriResult(
        shikimori_id=shikimori_id,
        title_romaji=title_romaji,
        title_english=None,
        title_russian=title_russian,
        synonyms=[],
    )


def _parse_detail_result(raw: dict) -> ShikimoriResult | None:
    """The only call that fills in `english`/`synonyms`, so it's where a
    malformed one actually reaches the game's answer key (issue #86).

    `english` no longer needs the list-indexing dance the REST version
    did: GraphQL's `Anime.english` is a plain nullable `String` scalar
    (the actual fix for issue #103, not just a defensive rewrite), so
    `parsing.optional_str` covers it exactly the way it covers `name`/
    `russian`.

    Returns None (skipped quietly, same as any other "not wanted"
    decision) when every title variant is empty and there are no
    synonyms either — see `parsing.has_answer_key` (issue #89): this is
    the function whose output actually reaches `stage_result()`, so this
    is the check that closes the unwinnable-game bug for real, not just
    for the picker button (see `_parse_search_result` above)."""
    shikimori_id = _parse_shikimori_id(raw)
    title_romaji = parsing.optional_str(raw, "name")
    title_english = parsing.optional_str(raw, "english")
    title_russian = parsing.optional_str(raw, "russian")
    synonyms = parsing.optional_str_list(raw, "synonyms")
    if not parsing.has_answer_key((title_romaji, title_english, title_russian), synonyms):
        logger.debug(
            "Shikimori id {shikimori_id} has no title in any variant and no synonyms, skipping",
            shikimori_id=shikimori_id,
        )
        return None
    return ShikimoriResult(
        shikimori_id=shikimori_id,
        title_romaji=title_romaji,
        title_english=title_english,
        title_russian=title_russian,
        synonyms=synonyms,
        clue_metadata=parsing.clue_metadata(
            year=parsing.field_of(raw.get("airedOn"), "year"),
            genres=parsing.entry_names(raw.get("genres"), kind="genre"),
            studios=parsing.entry_names(raw.get("studios")),
        ),
    )
