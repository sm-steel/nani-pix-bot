"""Telegram views for the Marathon, replay and ending card gallery."""

import re
from dataclasses import dataclass
from pathlib import Path

from telegram import InlineKeyboardButton

from nani_pix_bot.commands.helpers.ids import MAX_ID
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.seasons import ending_album as album
from nani_pix_bot.services.seasons import marathon, story_content, story_media

_KINDS = {
    "m": ("marathon", 0),
    "e": ("episode", len(marathon.THRESHOLDS)),
    "a": ("album", 0),
    "s": ("set", len(album.ALBUM)),
    "c": ("card", len(album.CARDS)),
    "d": ("display", len(album.CARDS)),
    "f": ("character", len(album.CARDS) * 4),
    "h": ("seasons", 0),
    "i": ("albums", 0),
}
_CODES = {kind: code for code, (kind, _) in _KINDS.items()}
_CALLBACK = re.compile(r"ny:([a-z]):([0-9]{1,10}):([0-9]{1,19}):([0-9]{1,3})")


@dataclass(frozen=True)
class Page:
    """A destination tied to one saved schedule and album owner."""

    kind: str
    season: int
    owner: int
    focus: int = 0

    def button(self, label: str, kind: str, focus: int = 0) -> InlineKeyboardButton:
        """Create a button that preserves schedule and owner."""
        return InlineKeyboardButton(
            label, callback_data=f"ny:{_CODES[kind]}:{self.season}:{self.owner}:{focus}"
        )


@dataclass(frozen=True)
class View:
    """A rendered archive page with optional media and buttons."""

    text: str
    rows: tuple[tuple[InlineKeyboardButton, ...], ...] = ()
    photo: bytes | None = None


def parse_page(data: str) -> Page | None:
    """Validate a complete archive callback before any storage or media lookup."""
    match = _CALLBACK.fullmatch(data)
    if match is None or match[1] not in _KINDS:
        return None
    kind, limit = _KINDS[match[1]]
    season, owner, focus = map(int, match.groups()[1:])
    if 0 < season < 2**31 and 0 < owner <= MAX_ID and min(1, limit) <= focus <= limit:
        return Page(kind, season, owner, focus)
    return None


def marathon_view(page: Page, progress: marathon.Progress, title: str, lang: str) -> View:
    """Show the natural count, next thresholds and links to released chapters."""
    lines = [title, t("marathon.progress", lang, count=progress.games)]
    rows = []
    for chapter, games in enumerate(marathon.THRESHOLDS, 1):
        if chapter in progress.chapters:
            title = story_content.scene(chapter, lang).title
            label = t("marathon.episode", lang, chapter=chapter, title=title)
            rows.append((page.button(label, "episode", chapter),))
        else:
            key = "marathon.gated" if chapter >= marathon.FINALE else "marathon.threshold"
            lines.append(t(key, lang, chapter=chapter, games=games))
    rows.append((page.button(t("album.menu", lang), "album"),))
    rows.append((page.button(t("newyear.archive", lang), "seasons"),))
    return View("\n".join(lines), tuple(rows))


def replay_view(
    page: Page, progress: marathon.Progress, lang: str, *, assets: Path = story_content.ASSETS
) -> View | None:
    """Open only a durable chapter grant, using dialogue when media is absent."""
    if page.focus not in progress.chapters:
        return None
    scene = story_content.scene(page.focus, lang)
    heading = t("marathon.episode", lang, chapter=page.focus, title=scene.title)
    image = story_media.photo(assets, scene.asset)
    rows = ((page.button(t("marathon.menu", lang), "marathon"),),)
    return View(_caption("\n".join((heading, "", *scene.lines)), image, lang), rows, image)


def _caption(text: str, image: bytes | None, lang: str) -> str:
    return text if image is not None else f"{text}\n\n{t('newyear.media_unavailable', lang)}"


def _album_meter(owned: frozenset[int], lang: str) -> str:
    return t("album.count", lang, owned=len(owned), total=len(album.CARDS))


def _album_index(page: Page, owned: frozenset[int], lang: str) -> View:
    rows = []
    for index, group in enumerate(album.ALBUM, 1):
        label = t(
            "album.set",
            lang,
            title=t(f"album.set.{group.key}", lang),
            owned=sum(card.number in owned for card in group.cards),
            total=len(group.cards),
        )
        rows.append((page.button(label, "set", index),))
    rows.append((page.button(t("marathon.menu", lang), "marathon"),))
    rows.append((page.button(t("newyear.archive", lang), "albums"),))
    return View(f"{t('album.menu', lang)}\n{_album_meter(owned, lang)}", tuple(rows))


def _album_set(page: Page, owned: frozenset[int], lang: str, assets: Path) -> View:
    group = album.ALBUM[page.focus - 1]
    buttons = tuple(
        page.button(
            t(f"album.card.{card.number}", lang)
            if card.number in owned
            else t("album.unknown", lang, number=card.number),
            "card",
            card.number,
        )
        for card in group.cards
    )
    previous = page.button(t("album.menu", lang), "album")
    title = t(f"album.set.{group.key}", lang)
    return View(
        f"{title}\n{_album_meter(owned, lang)}",
        (buttons[:3], buttons[3:], (previous,)),
        story_media.thumbnails(assets, group, owned),
    )


def _album_card(
    page: Page, owned: frozenset[int], viewer: int, lang: str, assets: Path
) -> View | None:
    if page.focus not in owned:
        return None
    card = album.CARDS[page.focus - 1]
    title = t(f"album.card.{card.number}", lang)
    image = story_media.photo(assets, card.asset)
    text = t("album.card", lang, title=title, number=card.number, total=len(album.CARDS))
    characters = tuple(
        page.button(t(f"newyear.cast.{key}", lang), "character", (card.number - 1) * 4 + index)
        for index, key in enumerate(card.characters, 1)
    )
    rows = [characters]
    if viewer == page.owner:
        rows.append((page.button(t("album.display", lang), "display", card.number),))
    index = (card.number - 1) // 6 + 1
    rows.append((page.button(t(f"album.set.{album.ALBUM[index - 1].key}", lang), "set", index),))
    return View(_caption(text, image, lang), tuple(rows), image)


def _character(page: Page, owned: frozenset[int], lang: str) -> View | None:
    index, character = divmod(page.focus - 1, 4)
    card = album.CARDS[index]
    if card.number not in owned or character >= len(card.characters):
        return None
    key = card.characters[character]
    name = t(f"newyear.cast.{key}", lang)
    text = t(f"newyear.cast.bio.{key}", lang)
    button = page.button(t(f"album.card.{card.number}", lang), "card", card.number)
    return View(f"{name}\n{text}", ((button,),))


def album_view(
    page: Page,
    owned: frozenset[int],
    viewer: int,
    lang: str,
    assets: Path = story_content.ASSETS,
) -> View | None:
    """Render a gallery page; full art and cast links both require the card grant."""
    if page.kind == "album":
        return _album_index(page, owned, lang)
    if page.kind == "set":
        return _album_set(page, owned, lang, assets)
    if page.kind == "character":
        return _character(page, owned, lang)
    return _album_card(page, owned, viewer, lang, assets)
