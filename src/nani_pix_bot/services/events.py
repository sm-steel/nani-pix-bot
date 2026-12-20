"""The event log's write side (issue: event log). `emit` appends one
`event_log` row in the caller's transaction and returns it as a
`LoggedEvent`. Telegram-free; every hook calls it from the one function
that already owns the state change (see the spec, §1)."""

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from loguru import logger
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import EventType
from nani_pix_bot.models.event_log import EventLog

_TRANSACTIONAL = "transactional_event_delivery"


def in_transactional_delivery(session: Session) -> bool:
    """Whether season dispatch is holding the schedule lock for the current action."""
    return _TRANSACTIONAL in session.info


@contextmanager
def transactional_delivery(session: Session) -> Iterator[None]:
    """Keep any events emitted by a feature handler in the same failure scope."""
    already_transactional = in_transactional_delivery(session)
    session.info[_TRANSACTIONAL] = True
    try:
        yield
    finally:
        if not already_transactional:
            session.info.pop(_TRANSACTIONAL, None)


@dataclass(frozen=True)
class Involved:
    """Who and what an event is about. All optional: an overthrow has only an
    actor, a pot payout has a game but a house-side payer."""

    actor_id: int | None = None
    subject_id: int | None = None
    game_id: int | None = None


@dataclass(frozen=True)
class LoggedEvent:
    id: int
    event_type: EventType
    actor_id: int | None
    subject_id: int | None
    game_id: int | None
    data: Mapping[str, Any]
    occurred_at: datetime


class EventRow(Protocol):
    """An event_log row, read-only: the ORM entity, or a plain column row
    with the same names (what a bulk history read selects)."""

    @property
    def id(self) -> int: ...
    @property
    def event_type(self) -> EventType | str: ...
    @property
    def actor_id(self) -> int | None: ...
    @property
    def subject_id(self) -> int | None: ...
    @property
    def game_id(self) -> int | None: ...
    @property
    def data(self) -> Mapping[str, Any] | str | None: ...
    @property
    def occurred_at(self) -> datetime: ...


class _JsonData(Mapping[str, Any]):
    """An event's data still as JSON text (a bulk history read selects it
    raw), decoded on first use: most of a year of group events are only
    counted or ordered, never looked into."""

    __slots__ = ("_raw", "_value")

    def __init__(self, raw: str) -> None:
        self._raw = raw
        self._value: dict[str, Any] | None = None

    def _decoded(self) -> dict[str, Any]:
        if self._value is None:
            self._value = json.loads(self._raw) or {}
        return self._value

    def __getitem__(self, key: str) -> Any:
        return self._decoded()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._decoded())

    def __len__(self) -> int:
        return len(self._decoded())

    def __repr__(self) -> str:
        return repr(self._decoded())


def bot_hosted(data: Mapping[str, Any]) -> bool:
    """A game event's `Game.bot_hosted`: Nani Pix started the game (HARD MODE
    or the boss), so its starter is no human host. Events logged before
    `boss_game` was recorded on them carry `hard_mode` only."""
    return bool(data.get("hard_mode") or data.get("boss_game"))


def _data(raw: Mapping[str, Any] | str | None) -> Mapping[str, Any]:
    return _JsonData(raw) if isinstance(raw, str) else dict(raw or {})


def as_utc(at: datetime) -> datetime:
    # DATETIME columns round-trip naive; they're UTC by convention.
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


def to_event(row: EventRow) -> LoggedEvent:
    return LoggedEvent(
        id=row.id,
        event_type=EventType(row.event_type),
        actor_id=row.actor_id,
        subject_id=row.subject_id,
        game_id=row.game_id,
        data=_data(row.data),
        occurred_at=as_utc(row.occurred_at),
    )


def _dispatch(session: Session, event: LoggedEvent) -> None:
    """Hands the event to the achievements consumer, in a savepoint: a broken
    achievement must never roll back the player's own action, so a failure
    discards only the achievement work (nested savepoints cover a reward
    cascade, where this re-enters via wallet.credit). A function-local
    import: the achievements package imports this module (and, via
    wallet, emit())."""
    from nani_pix_bot.services import achievements

    try:
        with session.begin_nested():
            achievements.on_event(session, event)
    except Exception:
        logger.opt(exception=True).error(
            "achievements failed on event {event_type} (row {event_id}); action kept",
            event_type=event.event_type.value,
            event_id=event.id,
        )


def _dispatch_seasons(session: Session, event: LoggedEvent) -> None:
    """The seasons' consumer, in its own savepoint for the same reason as
    _dispatch. Separate from it so the tests' "achievements off" fixture
    leaves seasons on; it's a no-op for games outside a season."""
    from nani_pix_bot.services.seasons import consumer

    try:
        with session.begin_nested():
            consumer.on_event(session, event)
    except Exception:
        logger.opt(exception=True).error(
            "seasons failed on event {event_type} (row {event_id}); action kept",
            event_type=event.event_type.value,
            event_id=event.id,
        )


def emit(session: Session, event_type: EventType, involved: Involved, **data: Any) -> LoggedEvent:
    from nani_pix_bot.services.seasons import dispatch

    row = EventLog(
        event_type=event_type,
        actor_id=involved.actor_id,
        subject_id=involved.subject_id,
        game_id=involved.game_id,
        data=data,
    )
    session.add(row)
    session.flush()
    # DEBUG: the state change itself is already logged at INFO by its owner.
    logger.debug(
        "event {event_type} logged (row {row_id})", event_type=event_type.value, row_id=row.id
    )
    event = to_event(row)
    result = dispatch.on_event(session, event)
    if result is dispatch.DispatchResult.DUPLICATE:
        session.delete(row)
    elif result is dispatch.DispatchResult.TRANSACTIONAL or in_transactional_delivery(session):
        with transactional_delivery(session):
            _dispatch_transactional(session, event)
    else:
        _dispatch(session, event)
        _dispatch_seasons(session, event)
    return event


def _dispatch_transactional(session: Session, event: LoggedEvent) -> None:
    """Keep feature state, achievements, payouts and lifecycle in one transaction."""
    from nani_pix_bot.services import achievements
    from nani_pix_bot.services.achievements.engine import game_digest
    from nani_pix_bot.services.seasons import consumer

    with game_digest(session, event):
        achievements.on_event(session, event)
        consumer.on_event(session, event, transactional=True)
