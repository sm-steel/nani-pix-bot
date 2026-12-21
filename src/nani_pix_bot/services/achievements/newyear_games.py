"""Translate Core's canonical game settlement into achievement facts."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.enums import EventType, GameStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season_progress import SeasonGameParticipant
from nani_pix_bot.services import game_activity, settings
from nani_pix_bot.services.achievements.newyear import Action, record_action
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.achievements.newyear_progress import Evidence, distinct
from nani_pix_bot.services.events import LoggedEvent, as_utc
from nani_pix_bot.services.seasons import dispatch

__all__ = ["handler_for"]

_GLITCH_WINS = {
    "dream_sequence": "color_theory",
    "broken_projector": "tech_support",
}
_END_STATUS = {EventType.GAME_WON: GameStatus.WON, EventType.GAME_UNSOLVED: GameStatus.UNSOLVED}


class Participant(Protocol):
    """Fields from Core's season game participant row."""

    @property
    def player_id(self) -> int: ...

    @property
    def hosted(self) -> bool: ...

    @property
    def companion_key(self) -> str | None: ...


class Completion(Protocol):
    """Fields from Core's natural completion row, stable on correction."""

    @property
    def ordinal(self) -> int: ...

    @property
    def completed_at(self) -> datetime: ...


class SeasonEvent(Protocol):
    """Fields used from Core's transactional dispatch envelope."""

    @property
    def game(self) -> Game: ...

    @property
    def event(self) -> LoggedEvent: ...

    @property
    def completion(self) -> Completion | None: ...


def handler_for(
    participants_for: Callable[[Session, int, int], Iterable[Participant]],
    glitch_for: Callable[[Game], str | None],
) -> Callable[[Session, SeasonEvent], None]:
    """Build the Core dispatch handler using the canonical participant reader."""

    def handle(session: Session, payload: SeasonEvent) -> None:
        game, completion = payload.game, payload.completion
        if game.season_id is None:
            return
        if completion is None:
            _late_clue_share(session, game, game.season_id, payload.event)
            return
        participants = participants_for(session, game.season_id, game.id)
        on_game_completed(
            session, Settlement(game, completion, payload.event, participants, glitch_for(game))
        )

    return handle


def _late_clue_share(session: Session, game: Game, season_id: int, event: LoggedEvent) -> None:
    if (
        event.event_type is EventType.CLUE_SHARED
        and event.actor_id is not None
        and game.status in _END_STATUS.values()
    ):
        action = Action(season_id, "clue_share", event.id, game.id)
        record_action(session, action, {event.actor_id: {"helping_hand": [str(game.id)]}})


def _participants(session: Session, season_id: int, game_id: int) -> Iterable[Participant]:
    stmt = select(SeasonGameParticipant).where(
        SeasonGameParticipant.season_id == season_id, SeasonGameParticipant.game_id == game_id
    )
    return session.scalars(stmt.with_for_update())


_core_handler = handler_for(_participants, lambda game: game.glitch_key)


def register() -> None:
    """Subscribe once to the transactional New Year completion signal."""
    dispatch.register(RUN_ID, _core_handler)


@dataclass(frozen=True)
class Settlement:
    """One completed game and its canonical human participants."""

    game: Game
    completion: Completion
    event: LoggedEvent
    participants: Iterable[Participant]
    glitch: str | None


@dataclass(frozen=True)
class _Clues:
    bought: set[int]
    shared: set[int]


def _clues(session: Session, event: LoggedEvent) -> _Clues:
    rows = session.execute(
        select(EventLog.actor_id, EventLog.event_type).where(
            EventLog.game_id == event.game_id,
            EventLog.id < event.id,
            EventLog.event_type.in_((EventType.CLUE_PURCHASED, EventType.CLUE_SHARED)),
        )
    )
    bought: set[int] = set()
    shared: set[int] = set()
    for player_id, kind in rows:
        if player_id is not None:
            target = bought if kind == EventType.CLUE_PURCHASED else shared
            target.add(player_id)
    return _Clues(bought, shared)


def _companion_facts(
    facts: Evidence, player: Participant, glitch: str | None, *, won: bool
) -> None:
    companion = (player.companion_key or "").rsplit(".", 1)[-1]
    facts["first_walk"] = int(bool(companion))
    facts["pixel_twins"] = int(companion == "glitch" and glitch is not None)
    facts["snow_day"] = int(companion == "yuki" and glitch == "microsleep" and won)


def _win_facts(
    facts: Evidence, settled: Settlement, player_id: int, day: str, clues: _Clues
) -> None:
    data = settled.event.data
    stage: int = data.get("stage", 0)
    ordinal = settled.completion.ordinal
    distinct(facts, "_wins", (ordinal,))
    if stage in (1, 2) and not settled.game.hard_mode:
        distinct(facts, "opening_theme", (ordinal,))
    if stage in range(1, 6) and not settled.game.hard_mode:
        distinct(facts, "sharp_eyes", (stage,))
    facts.update(
        nail_biter=int(stage == 5),
        solo_act=int(data.get("winner_wrong") == 0),
        power_of_friendship=int(bool(clues.shared - {player_id})),
    )
    if settled.glitch:
        _glitch_win_facts(facts, settled, settled.glitch, day, player_id in clues.bought)


def _glitch_win_facts(
    facts: Evidence, settled: Settlement, glitch: str, day: str, bought: bool
) -> None:
    stage = settled.event.data.get("stage", 0)
    distinct(facts, "wide_awake", (settled.completion.ordinal,))
    distinct(facts, "master_tuner", (glitch,))
    if key := _GLITCH_WINS.get(glitch):
        facts[key] = 1
    if glitch == "dream_sequence":
        distinct(facts, "_dream_win_days", (day,))
    facts.update(
        no_spoilers=int(not bought),
        five_more_minutes=int(glitch == "microsleep" and stage == 5),
        wrong_anime_right_answer=int(glitch == "wrong_channel" and stage == 1),
    )


def _player_facts(
    player: Participant, settled: Settlement, day: str, guesser_count: int
) -> Evidence:
    ordinal = settled.completion.ordinal
    player_id = player.player_id
    facts: Evidence = {
        "marathon_runner": [str(ordinal)],
        "club_regular": [day],
        "new_calendar": int(day[5:] == "01-01"),
    }
    if player.hosted:
        distinct(facts, "club_host", (ordinal,))
        facts["full_house"] = int(guesser_count >= 4)
    if settled.glitch:
        distinct(facts, "signal_restored", (settled.glitch,))
    won = settled.game.status is GameStatus.WON and settled.game.winner_id == player_id
    _companion_facts(facts, player, settled.glitch, won=won)
    return facts


def on_game_completed(
    session: Session, settled: Settlement, *, backfill: bool = False
) -> list[AchievementGrant]:
    """Consume Core's terminal result before it finalizes a closing schedule."""
    game, event = settled.game, settled.event
    if game.season_id is None or event.game_id != game.id:
        return []
    if game.status is not _END_STATUS.get(event.event_type):
        return []
    players = tuple(settled.participants)
    day = (
        as_utc(settled.completion.completed_at)
        .astimezone(settings.get_group_timezone(session))
        .date()
        .isoformat()
    )
    clues = _clues(session, event)
    guessers = len(game_activity.guessers(session, game))
    evidence = {
        player.player_id: _player_facts(player, settled, day, guessers) for player in players
    }
    for sharer in clues.shared:
        distinct(evidence.setdefault(sharer, {}), "helping_hand", (game.id,))
    winner = game.winner_id
    if event.event_type is EventType.GAME_WON and winner is not None:
        # A manual result can name a winner without a recorded guess.
        _win_facts(evidence.setdefault(winner, {}), settled, winner, day, clues)
    action = Action(
        game.season_id,
        "participation" if backfill else "game",
        game.id,
        game.id,
        settled.completion.ordinal,
    )
    return record_action(session, action, evidence)
