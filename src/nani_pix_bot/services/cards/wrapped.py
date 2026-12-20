"""Localized share card and plain-text caption for a private annual recap."""

from dataclasses import dataclass

from PIL import ImageDraw

from nani_pix_bot.seasons import registry
from nani_pix_bot.services import i18n
from nani_pix_bot.services.cards.glass import gradient, with_grid
from nani_pix_bot.services.cards.render import CARD_SIZE, _fit, _png, font
from nani_pix_bot.services.wrapped import MOSCOW, YEAR, FavoriteAnime, Wrapped

_INK = "#fff4e8"
_MUTED = "#dfd4ec"
_AMBER = "#ffc388"
_SEASON_LIMIT = 3


@dataclass(frozen=True)
class _Card:
    title: str
    name: str
    hero: tuple[tuple[str, str], ...]
    details: tuple[tuple[str, str], ...]
    notes: tuple[str, ...]


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _peak(label: str, games: int, tied: int, lang: str) -> str:
    value = i18n.t("wrapped.peak", lang, label=label, games=games)
    if tied > 1:
        value = f"{i18n.t('wrapped.tied', lang, count=tied)} · {value}"
    return value


def _anime(anime: FavoriteAnime | None, lang: str) -> str:
    if anime is None:
        return "—"
    return _peak(_short(anime.title(lang), 120), anime.games, anime.tied, lang)


def _month(recap: Wrapped, lang: str) -> str:
    month = recap.busiest_month
    if month is None:
        return "—"
    label = i18n.t(f"achievement.month.{month.month}", lang)
    return _peak(label, month.games, month.tied, lang)


def _fastest(recap: Wrapped, lang: str) -> str:
    results = (
        ("wrapped.stage", recap.earliest_stage),
        ("wrapped.turn", recap.earliest_turn),
    )
    return " · ".join(i18n.t(key, lang, number=value) for key, value in results if value) or "—"


def _seasons(recap: Wrapped, lang: str) -> str:
    names = []
    for row in recap.seasons[:_SEASON_LIMIT]:
        run = registry.get(row.run_id)
        name = run.name(lang) if run is not None else i18n.t("wrapped.unknown_season", lang)
        names.append(
            i18n.t(
                "wrapped.season_games", lang, name=_short(name, 46), played=row.played, won=row.won
            )
        )
    if len(recap.seasons) > _SEASON_LIMIT:
        names.append(i18n.t("wrapped.more_seasons", lang, count=len(recap.seasons) - _SEASON_LIMIT))
    return " · ".join(names) or "—"


def _notes(recap: Wrapped, lang: str) -> tuple[str, ...]:
    notes = []
    if recap.partial:
        notes.append(i18n.t("wrapped.partial", lang))
    start = recap.coverage_start
    if start is not None:
        date = start.astimezone(MOSCOW).date().isoformat()
        notes.append(i18n.t("wrapped.coverage", lang, date=date))
    if recap.in_progress:
        notes.append(i18n.t("wrapped.in_progress", lang))
    return tuple(notes)


def _content(recap: Wrapped, name: str, lang: str) -> _Card:
    entries = (
        ("played", str(recap.played)),
        ("hosted", str(recap.hosted)),
        ("won", str(recap.won)),
        ("anime", _anime(recap.anime, lang)),
        ("month", _month(recap, lang)),
        ("fastest", _fastest(recap, lang)),
        ("achievements", str(recap.achievements)),
        ("pixels", i18n.t("wrapped.ledger", lang, earned=recap.earned, spent=recap.spent)),
        ("seasons", _seasons(recap, lang)),
    )
    localized = tuple((i18n.t(f"wrapped.{key}", lang), value) for key, value in entries)
    return _Card(
        i18n.t("wrapped.title", lang, year=YEAR),
        _short(name, 64),
        localized[:3],
        localized[3:],
        _notes(recap, lang),
    )


def _draw_row(
    draw: ImageDraw.ImageDraw, origin: tuple[int, int], item: tuple[str, str], size: int
) -> None:
    x, y = origin
    label, value = item
    draw.text((x, y), label, font=font(20, bold=True), fill=_MUTED)
    number_font = font(size, bold=True)
    draw.text((x, y + 29), _fit(draw, value, number_font, 522), font=number_font, fill=_INK)


def _draw(card: _Card) -> bytes:
    image = with_grid(gradient(CARD_SIZE))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1199, 629), outline=_AMBER, width=6)
    draw.text((52, 33), card.title, font=font(48, bold=True), fill=_AMBER)
    name_font = font(27)
    draw.text((52, 100), _fit(draw, card.name, name_font, 1096), font=name_font, fill=_INK)
    for column, item in enumerate(card.hero):
        x = 52 + column * 367
        draw.rounded_rectangle((x, 155, x + 347, 262), radius=16, fill="#392846")
        _draw_row(draw, (x + 20, 167), item, 48)
    for index, item in enumerate(card.details):
        row, column = divmod(index, 2)
        _draw_row(draw, (52 + column * 562, 294 + row * 84), item, 25)
    for row, note in enumerate(card.notes):
        draw.text((52, 550 + row * 23), note, font=font(17), fill=_MUTED)
    return _png(image)


def compose_wrapped(recap: Wrapped, name: str, lang: str) -> tuple[bytes, str]:
    """Render a PNG and an accessible caption with the same private recap."""
    card = _content(recap, name, lang)
    lines = (f"{label} · {value}" for label, value in (*card.hero, *card.details))
    caption = "\n".join((card.title, card.name, "", *lines, *card.notes))
    return _draw(card), caption
