"""Transactional game event handlers for runs with feature content."""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from enum import Enum, auto

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from nani_pix_bot.models.enums import EventType, GameStatus, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion
from nani_pix_bot.seasons import registry
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.events import LoggedEvent, transactional_delivery
from nani_pix_bot.services.seasons import participation, progress

__all__ = ["SeasonEvent", "register"]

_END_STATUS = {EventType.GAME_WON: GameStatus.WON, EventType.GAME_UNSOLVED: GameStatus.UNSOLVED}
_GAME_EVENTS = {*_END_STATUS, EventType.GAME_ACTIVATED, EventType.GUESS, EventType.CLUE_SHARED}


@dataclass(frozen=True)
class SeasonEvent:
    """The raw event and feature entitlements available in its transaction."""

    season: SeasonSchedule
    game: Game
    event: LoggedEvent
    completion: SeasonGameCompletion | None = None
    new_participants: tuple[int, ...] = ()
    first_win: bool = False
    first_completion: bool = False


class DispatchResult(Enum):
    """How the event log should deliver the event to its regular consumers."""

    LEGACY = auto()
    TRANSACTIONAL = auto()
    DUPLICATE = auto()


_Handler = Callable[[Session, SeasonEvent], None]
_handlers: dict[str, list[_Handler]] = {}


def register(run_id: str, handler: _Handler) -> None:
    """Register a handler once, preserving registration order."""
    handlers = _handlers.setdefault(run_id, [])
    if handler not in handlers:
        handlers.append(handler)


def tracks(run_id: str) -> bool:
    """Whether the run uses the transactional feature pipeline."""
    run = registry.get(run_id)
    return run_id in _handlers or (run is not None and run.content is not None)


def lock_result(session: Session, game: Game, *, won: bool) -> None:
    """Reject a stale terminal transition before it changes the game or pays anyone."""
    allowed = (GameStatus.ACTIVE, GameStatus.VOTING)
    lock_action(session, game, (*allowed, GameStatus.UNSOLVED) if won else allowed)


def lock_unsolved(game: Game) -> None:
    """Lock an attached tagged game before its unsolved transition."""
    if (session := object_session(game)) is not None:
        lock_result(session, game, won=False)


def lock_action(
    session: Session, game: Game, allowed: tuple[GameStatus, ...], *, refresh: bool = False
) -> None:
    """Serialize tagged game writes with completion and the season boundary."""
    season = session.get(SeasonSchedule, game.season_id) if game.season_id is not None else None
    if season is None or not tracks(season.run_id):
        return
    progress.lock_season(session, season.id)
    prior = select(Game.status).where(Game.id == game.id).with_for_update()
    with session.no_autoflush:
        status = session.scalar(prior)
    if status not in allowed:
        raise ValueError(f"game {game.id} cannot settle from status {status}")
    if refresh:
        session.refresh(game, with_for_update=True)


def _claim_signal(session: Session, season_id: int, game_id: int, event: LoggedEvent) -> bool:
    if event.event_type is EventType.GAME_ACTIVATED:
        return progress.claim(session, season_id, "game_activation", str(game_id))
    if event.event_type is EventType.GUESS:
        return event.actor_id is not None and progress.claim(
            session, season_id, "game_first_guess", f"{game_id}/{event.actor_id}"
        )
    purchase_id = event.data.get("purchase_id")
    if not isinstance(purchase_id, int):
        return progress.claim(session, season_id, "game_clue_event", str(event.id))
    # A title-shape purchase can be published again after it gains letters.
    letters = ",".join(sorted(event.data.get("revealed", ())))
    return progress.claim(session, season_id, "game_clue_share", f"{purchase_id}/{letters}")


def _deliver(session: Session, payload: SeasonEvent) -> None:
    from nani_pix_bot.services.achievements.engine import digest

    batch = (
        digest(session, payload.game.id)
        if payload.completion and payload.season.run_id == RUN_ID
        else nullcontext()
    )
    with transactional_delivery(session), batch:
        for handler in _handlers.get(payload.season.run_id, ()):
            handler(session, payload)


def _on_end(session: Session, payload: SeasonEvent, expected: GameStatus) -> DispatchResult:
    if payload.game.status != expected:
        return DispatchResult.DUPLICATE
    result = participation.settle(session, payload.game, payload.season.id, payload.event)
    if not (result.first_completion or result.first_win):
        return DispatchResult.DUPLICATE
    session.flush()
    _deliver(
        session,
        SeasonEvent(
            payload.season,
            payload.game,
            payload.event,
            result.completion,
            result.new_participants,
            result.first_win,
            result.first_completion,
        ),
    )
    return DispatchResult.TRANSACTIONAL


def _locked_season(session: Session, game: Game) -> SeasonSchedule | None:
    season = session.get(SeasonSchedule, game.season_id) if game.season_id is not None else None
    if season is None or not tracks(season.run_id):
        return None
    season = progress.lock_season(session, season.id)
    if season is not None and season.status in (SeasonStatus.ACTIVE, SeasonStatus.CLOSING):
        return season
    return None


def on_event(session: Session, event: LoggedEvent) -> DispatchResult:
    """Settle a tagged game event before the regular consumers and lifecycle."""
    if event.game_id is None or event.event_type not in _GAME_EVENTS:
        return DispatchResult.LEGACY
    game = session.get(Game, event.game_id)
    season = _locked_season(session, game) if game is not None else None
    if game is None or season is None:
        return DispatchResult.LEGACY
    payload = SeasonEvent(season, game, event)
    if expected := _END_STATUS.get(event.event_type):
        return _on_end(session, payload, expected)
    if _claim_signal(session, season.id, game.id, event):
        if event.event_type is EventType.GAME_ACTIVATED:
            participation.capture_companions(session, game)
        _deliver(session, payload)
    elif event.event_type is not EventType.GUESS:
        return DispatchResult.DUPLICATE
    return DispatchResult.TRANSACTIONAL
