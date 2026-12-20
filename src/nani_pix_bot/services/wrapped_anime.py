"""Group recap games by stable anime IDs and exact manual titles."""

from collections import defaultdict

from nani_pix_bot.models.game import Game

_Identity = tuple[str, int | str]


def _keys(game: Game) -> list[_Identity]:
    keys: list[_Identity] = [
        (provider, value)
        for provider, value in (
            ("anilist", game.anilist_id),
            ("shikimori", game.shikimori_id),
            ("tenrai", game.tenrai_id),
            ("tmdb", game.tmdb_id),
        )
        if value is not None
    ]
    if keys:
        return keys
    title = game.title_romaji or game.title_english or game.title_russian or game.title_native
    return [("title", " ".join(title.casefold().split()))] if title else []


def _root(parents: dict[_Identity, _Identity], key: _Identity) -> _Identity:
    while parents[key] != key:
        key = parents[key]
    return key


def favorite_games(games: list[Game]) -> tuple[Game, int, int] | None:
    """Return a recent representative, its play count and the number tied for first."""
    parents: dict[_Identity, _Identity] = {}
    identified: list[tuple[_Identity, Game]] = []
    for game in games:
        keys = _keys(game)
        if not keys:
            continue
        roots = [_root(parents, parents.setdefault(key, key)) for key in keys]
        for root in roots[1:]:
            parents[root] = roots[0]
        identified.append((keys[0], game))
    groups: dict[_Identity, list[Game]] = defaultdict(list)
    for key, game in identified:
        groups[_root(parents, key)].append(game)
    if not groups:
        return None
    peak = max(map(len, groups.values()))
    leaders = [group[-1] for group in groups.values() if len(group) == peak]
    representative = max(leaders, key=lambda game: (game.ended_at or game.created_at, game.id))
    return representative, peak, len(leaders)
