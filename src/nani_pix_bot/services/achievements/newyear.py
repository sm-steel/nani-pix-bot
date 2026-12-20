"""Persist and award New Year achievement progress in the caller's transaction."""

from dataclasses import dataclass
from typing import Literal

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.newyear_achievement import NewYearAchievementAction
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services.achievements import engine, newyear_actions, newyear_progress
from nani_pix_bot.services.achievements.definitions import reached
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID, SLOTS
from nani_pix_bot.services.achievements.newyear_progress import PlayerEvidence
from nani_pix_bot.services.events import LoggedEvent, as_utc
from nani_pix_bot.services.seasons import schedule

Source = Literal[
    "game",
    "album",
    "companion",
    "room",
    "friendship",
    "gift_send",
    "gift_open",
    "gift_equip",
    "tip",
    "fortune",
    "item",
    "shop",
    "objective",
]


@dataclass(frozen=True)
class Action:
    """One stable producer ID within its source and original season schedule."""

    season_id: int
    source: Source
    source_id: str | int
    game_id: int | None = None
    game_ordinal: int | None = None


_AFTER_CLOSE = frozenset({"game", "gift_open", "gift_equip"})


def period_key(season_id: int) -> str:
    """The compact grant scope for one New Year schedule."""
    return f"ny:{season_id}"


def _action_key(action: Action) -> str:
    return f"{action.source}:{action.source_id}"


def tip_action(session: Session, event: LoggedEvent) -> tuple[Action, PlayerEvidence] | None:
    """Translate a settled tip during this run's active window."""
    sender, recipient = event.actor_id, event.subject_id
    if sender is None or recipient is None or sender == recipient or event.data.get("reversal"):
        return None
    season = schedule.active(session)
    if season is None or season.run_id != RUN_ID:
        return None
    if (
        not as_utc(season.started_at or season.start_at)
        <= event.occurred_at
        < as_utc(season.end_at)
    ):
        return None
    return Action(season.id, "tip", event.id), {sender: newyear_actions.tip(recipient)}


def _eligible(session: Session, season: SeasonSchedule | None, action: Action) -> bool:
    if season is None or season.run_id != RUN_ID:
        return False
    if season.status in (SeasonStatus.ACTIVE, SeasonStatus.CLOSING):
        allowed = True
    else:
        allowed = season.status == SeasonStatus.ENDED and action.source in _AFTER_CLOSE
    if action.game_id is None:
        return allowed
    game = session.get(Game, action.game_id)
    return allowed and game is not None and game.season_id == season.id


def _scoped_grants(season_id: int):
    return select(AchievementGrant).where(AchievementGrant.period_key == period_key(season_id))


def grants_for(session: Session, season_id: int, player_id: int) -> list[AchievementGrant]:
    """The actual paid amounts and points in the player's historical gallery."""
    return list(
        session.scalars(_scoped_grants(season_id).where(AchievementGrant.player_id == player_id))
    )


def _evidence(season_id: int):
    return select(NewYearAchievementAction.game_ordinal, NewYearAchievementAction.evidence).where(
        NewYearAchievementAction.season_id == season_id
    )


def progress_for(session: Session, season_id: int, player_id: int) -> dict[str, int]:
    """Read the player's threshold values from one schedule, including after close."""
    rows = session.execute(_evidence(season_id)).tuples()
    return newyear_progress.values(rows, {player_id}).get(player_id, {})


def _award_requests(
    session: Session, action: Action, changed_players: set[int] | None
) -> list[engine.GrantRequest]:
    key = period_key(action.season_id)
    values = newyear_progress.values(
        session.execute(_evidence(action.season_id).with_for_update()).tuples(),
        changed_players,
    )
    held = _scoped_grants(action.season_id).where(AchievementGrant.player_id.in_(values))
    existing = {
        (grant.player_id, grant.key, grant.tier)
        for grant in session.scalars(held.with_for_update())
    }
    return [
        engine.GrantRequest(player_id, slot.definition.key, tier, key)
        for player_id, progress in sorted(values.items())
        for slot in SLOTS
        for tier in range(1, reached(slot.definition, progress.get(slot.key, 0)) + 1)
        if (player_id, slot.definition.key, tier) not in existing
    ]


def record_action(
    session: Session, action: Action, evidence: PlayerEvidence
) -> list[AchievementGrant]:
    """Apply a finalized action once. Game corrections replace its original evidence."""
    season = session.get(
        SeasonSchedule, action.season_id, populate_existing=True, with_for_update=True
    )
    if not _eligible(session, season, action):
        return []
    origin = _action_key(action)
    row = session.get(NewYearAchievementAction, (action.season_id, origin), with_for_update=True)
    payload = {str(player_id): facts for player_id, facts in evidence.items()}
    if row is None:
        session.add(
            NewYearAchievementAction(
                season_id=action.season_id,
                origin=origin,
                game_ordinal=action.game_ordinal,
                evidence=payload,
            )
        )
    elif action.source == "game" and row.evidence != payload:
        row.evidence = payload
    else:
        return []
    session.flush()
    changed = None if action.game_ordinal in (80, 150) else set(evidence)
    with engine.digest(session, action.game_id):
        grants = [
            engine.grant(session, request) for request in _award_requests(session, action, changed)
        ]
    logger.debug(
        "recorded New Year achievement progress for {origin}",
        origin=origin,
        season_id=action.season_id,
        game_id=action.game_id,
        unlocks=len(grants),
    )
    return grants
