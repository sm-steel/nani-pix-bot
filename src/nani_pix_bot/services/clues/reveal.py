"""Determine what text clues can still reveal in a round."""

import secrets
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models import CluePurchase, Game, Player
from nani_pix_bot.models.enums import ClueKind, EventType
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n
from nani_pix_bot.services.clues import text
from nani_pix_bot.services.game import TitleField, guesses

METADATA_KINDS = {ClueKind.YEAR, ClueKind.GENRES, ClueKind.STUDIO}
_SHAPE_KINDS = {ClueKind.BLUEPRINT, ClueKind.TITLE_SHAPE}
_LEGACY_LETTERS = {ClueKind.FIRST_LETTER, ClueKind.LAST_LETTER}


@dataclass
class _Knowledge:
    positions: set[int] = field(default_factory=set)
    shape: bool = False


def metadata_value(game: Game, kind: ClueKind) -> str:
    """Return displayable round metadata for a clue, or an empty string."""
    data = game.clue_metadata or {}
    value = data.get(kind.value)
    if kind is ClueKind.YEAR:
        return str(value) if type(value) is int and value > 0 else ""
    if kind is ClueKind.GENRES and isinstance(value, list):
        return ", ".join(
            genre.strip() for genre in value if isinstance(genre, str) and genre.strip()
        )
    return value.strip() if kind is ClueKind.STUDIO and isinstance(value, str) else ""


def _endpoints(positions: list[int], kinds: set[ClueKind]) -> set[int]:
    if not positions:
        return set()
    ends = set()
    if kinds & {ClueKind.FIRST_LETTER, ClueKind.BLUEPRINT}:
        ends.add(positions[0])
    if kinds & {ClueKind.LAST_LETTER, ClueKind.BLUEPRINT}:
        ends.add(positions[-1])
    return ends


def _shares(session: Session, game: Game) -> list[EventLog]:
    return list(
        session.scalars(
            select(EventLog).where(
                EventLog.game_id == game.id, EventLog.event_type == EventType.CLUE_SHARED
            )
        )
    )


def purchases(session: Session, game_id: int, player_id: int) -> list[CluePurchase]:
    """Return the player's clue purchases for this round."""
    return list(
        session.scalars(
            select(CluePurchase).where(
                CluePurchase.game_id == game_id, CluePurchase.player_id == player_id
            )
        )
    )


def _legacy_shared(share: EventLog, title_field: TitleField, positions: list[int]) -> _Knowledge:
    kind = share.data.get("kind")
    message = share.data.get("text", "")
    if not any(
        f"{i18n.t(f'title_field.{title_field.value}', lang)}:" in message for lang in ("en", "ru")
    ):
        return _Knowledge()
    revealed = {kind, *share.data.get("revealed", ())}
    kinds = {letter for letter in _LEGACY_LETTERS if letter in revealed}
    return _Knowledge(_endpoints(positions, kinds), kind == ClueKind.TITLE_SHAPE)


def _shared(share: EventLog, title_field: TitleField, positions: list[int]) -> _Knowledge:
    if "title_positions" in share.data:
        return _Knowledge(
            set(share.data["title_positions"].get(title_field.value, ())),
            title_field.value in share.data.get("title_shapes", ()),
        )
    return _legacy_shared(share, title_field, positions)


def public_shapes(session: Session, game: Game, lang: str) -> dict[TitleField, set[int]]:
    """Return only title forms and letter positions already posted to the group."""
    shares = _shares(session, game)
    shapes = {}
    for field_name, title in game_service.clue_titles(game, lang):
        positions = text.letter_positions(title, numbers_matter=bool(game.numbers_matter))
        clues = [_shared(share, field_name, positions) for share in shares]
        if any(clue.shape for clue in clues):
            shapes[field_name] = {offset for clue in clues for offset in clue.positions}
    return shapes


def letter_for(saved: dict[str, str], field: TitleField) -> str | None:
    """Read the field's roll, falling back to the single letter on older purchases."""
    return saved.get(field.value, saved.get("letter"))


def _private_knowledge(
    field: TitleField, title: str, rows: list[CluePurchase], *, numbers_matter: bool
) -> _Knowledge:
    kinds = {ClueKind(row.kind) for row in rows}
    positions = text.letter_positions(title, numbers_matter=numbers_matter)
    known = _Knowledge(_endpoints(positions, kinds), bool(kinds & _SHAPE_KINDS))
    for row in rows:
        if row.kind == ClueKind.RANDOM_LETTER and row.reveal:
            known.positions.update(
                text.occurrences(
                    title, letter_for(row.reveal, field), numbers_matter=numbers_matter
                )
            )
    return known


def _title_knowledge(
    session: Session, game: Game, buyer: Player, lang: str
) -> list[tuple[TitleField, str, _Knowledge]]:
    rows = purchases(session, game.id, buyer.telegram_user_id)
    shares = _shares(session, game)
    partials = guesses.partial_reveals(session, game.id)
    numbers_matter = bool(game.numbers_matter)
    result = []
    for title_field, title in game_service.clue_titles(game, lang):
        known = _private_knowledge(title_field, title, rows, numbers_matter=numbers_matter)
        positions = text.letter_positions(title, numbers_matter=numbers_matter)
        for share in shares:
            shared = _shared(share, title_field, positions)
            known.shape |= shared.shape
            known.positions.update(shared.positions)
        for partial in partials:
            shown = text.partial_positions(title, partial, numbers_matter=numbers_matter)
            if shown is not None:
                known.shape = True
                known.positions.update(shown)
        result.append((title_field, title, known))
    return result


def _candidate_letters(
    titles: list[tuple[TitleField, str, _Knowledge]], *, numbers_matter: bool
) -> dict[str, list[str]]:
    options = {}
    for field_name, title, known in titles:
        positions = text.letter_positions(title, numbers_matter=numbers_matter)
        # A roll must reveal something beyond the two ends shown by Title Blueprint.
        letters = {title[i].casefold() for i in positions[1:-1]}
        letters.difference_update(title[i].casefold() for i in positions if i in known.positions)
        if letters:
            options[field_name.value] = sorted(letters)
    return options


def available(session: Session, game: Game, buyer: Player, kind: ClueKind, lang: str) -> bool:
    """Whether this title or metadata clue can give the buyer new information."""
    if kind != ClueKind.RANDOM_LETTER and any(
        share.data.get("kind") == kind
        or (kind is ClueKind.BLUEPRINT and "blueprint_id" in share.data)
        for share in _shares(session, game)
    ):
        return False
    if kind in METADATA_KINDS:
        return bool(metadata_value(game, kind))
    titles = _title_knowledge(session, game, buyer, lang)
    numbers_matter = bool(game.numbers_matter)
    if kind is ClueKind.RANDOM_LETTER:
        return bool(_candidate_letters(titles, numbers_matter=numbers_matter))
    for _, title, known in titles:
        positions = text.letter_positions(title, numbers_matter=numbers_matter)
        if positions and (not known.shape or {positions[0], positions[-1]} - known.positions):
            return True
    return False


def roll(session: Session, game: Game, buyer: Player, lang: str) -> dict[str, str]:
    """Save one independent character for each distinct title with hidden letters."""
    titles = _title_knowledge(session, game, buyer, lang)
    candidates = _candidate_letters(titles, numbers_matter=bool(game.numbers_matter))
    return {"lang": lang, **{key: secrets.choice(options) for key, options in candidates.items()}}


def shared_title_details(
    game: Game, row: CluePurchase, owned: set[ClueKind], lang: str
) -> tuple[dict[str, list[int]], list[str]]:
    """Record the positions and shapes a title clue posts to the group."""
    kind = ClueKind(row.kind)
    saved = row.reveal or {}
    kinds = {kind}
    if kind is ClueKind.RANDOM_LETTER and ClueKind.BLUEPRINT in owned:
        kinds.add(ClueKind.BLUEPRINT)
    if kind is ClueKind.TITLE_SHAPE:
        kinds.update(owned & _LEGACY_LETTERS)
    revealed = {}
    shapes = []
    numbers_matter = bool(game.numbers_matter)
    for title_field, title in game_service.clue_titles(game, saved.get("lang", lang)):
        positions = text.letter_positions(title, numbers_matter=numbers_matter)
        shown = _endpoints(positions, kinds)
        if kind is ClueKind.RANDOM_LETTER:
            shown.update(
                text.occurrences(
                    title, letter_for(saved, title_field), numbers_matter=numbers_matter
                )
            )
        revealed[title_field.value] = sorted(shown)
        if kinds & _SHAPE_KINDS:
            shapes.append(title_field.value)
    return revealed, shapes
