"""Apply New Year gift and trophy entitlements to shared season events."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import CurrencyReason, EventType
from nani_pix_bot.models.season import SeasonObjective, SeasonSchedule
from nani_pix_bot.models.season_progress import (
    PlayerProgress,
    SeasonGameCompletion,
    SeasonGameParticipant,
)
from nani_pix_bot.services import settings
from nani_pix_bot.services.events import LoggedEvent, as_utc
from nani_pix_bot.services.ny27_cabinet import TrophyAward, award_progress, grant
from nani_pix_bot.services.ny27_gift_store import earn
from nani_pix_bot.services.ny27_gifts import RUN_ID
from nani_pix_bot.services.ny27_social import friendship
from nani_pix_bot.services.ny27_social.catalogue import ALBUM_ITEM_IDS, FRIENDSHIP, PETS
from nani_pix_bot.services.ny27_social.state import item_id
from nani_pix_bot.services.ny27_trophies import TrophyProgress, closing_awards
from nani_pix_bot.services.seasons import progress
from nani_pix_bot.services.seasons.dispatch import SeasonEvent

_WIN = "ny27_trophy_win"
_MILESTONES = {80: "marathon_medal", 150: "true_ending_crystal"}
_COLLECTION_ITEMS = tuple(
    f"{RUN_ID}/{prefix}"
    for prefix in (
        "album_card.",
        "companion.",
        "portrait.friend_",
    )
)
_PETS = frozenset(item_id("companion", key) for key in PETS)


def _wins(session: Session, season_id: int, player_id: int) -> list[PlayerProgress]:
    return list(
        session.scalars(
            select(PlayerProgress).where(
                PlayerProgress.player_id == player_id,
                PlayerProgress.kind == _WIN,
                PlayerProgress.key.startswith(f"{season_id}:"),
            )
        )
    )


def _tip_counts(session: Session, season: SeasonSchedule) -> dict[int, int]:
    transfer = CurrencyTransfer
    reverse = aliased(CurrencyTransfer)
    start = season.started_at or season.start_at
    tips = session.execute(
        select(
            transfer.from_player_id,
            func.count(func.distinct(transfer.to_player_id)),
        )
        .where(
            transfer.reason == CurrencyReason.TIP,
            transfer.created_at >= start,
            transfer.created_at < season.end_at,
            ~select(reverse.id).where(reverse.reverses_id == transfer.id).exists(),
        )
        .group_by(transfer.from_player_id)
    )
    return {player_id: count for player_id, count in tips if player_id is not None}


def _collection_stats(session: Session, season_id: int, player_id: int) -> TrophyProgress:
    points = friendship.scores(session, player_id)
    held = session.execute(
        select(OwnedItem.item_id, OwnedItem.season_id).where(
            OwnedItem.player_id == player_id,
            OwnedItem.item_id.startswith(f"{RUN_ID}/"),
        )
    ).all()
    return TrophyProgress(
        max_friendships=sum(value >= FRIENDSHIP[-1] for value in points.values()),
        pets=sum(key in _PETS for key, _ in held),
        cards=sum(key in ALBUM_ITEM_IDS and origin == season_id for key, origin in held),
    )


def on_inventory_event(session: Session, event: LoggedEvent) -> None:
    """Recheck collection trophies when an item grant moves a collection."""
    if event.event_type != EventType.ITEM_GAINED or event.actor_id is None:
        return
    key, season_id = event.data.get("item_id"), event.data.get("season_id")
    if not isinstance(key, str) or not key.startswith(_COLLECTION_ITEMS):
        return
    season = session.get(SeasonSchedule, season_id) if isinstance(season_id, int) else None
    if season is not None and season.run_id == RUN_ID:
        stats = _collection_stats(session, season.id, event.actor_id)
        award_progress(session, season, event.actor_id, stats, event.occurred_at)


def _play_stats(session: Session, season_id: int, player_id: int) -> TrophyProgress:
    participant = SeasonGameParticipant
    completion = SeasonGameCompletion
    rows = list(
        session.execute(
            select(participant.hosted, completion.completed_at)
            .join_from(
                participant,
                completion,
            )
            .where(participant.season_id == season_id, participant.player_id == player_id)
        )
    )
    tz = settings.get_group_timezone(session)
    wins = [row.data for row in _wins(session, season_id, player_id)]
    objectives = (
        session.scalar(
            select(func.count())
            .select_from(SeasonObjective)
            .where(
                SeasonObjective.season_id == season_id,
                SeasonObjective.player_id == player_id,
            )
        )
        or 0
    )
    return replace(
        _collection_stats(session, season_id, player_id),
        early_wins=sum(win["early"] for win in wins),
        active_days=len({as_utc(when).astimezone(tz).date() for _, when in rows}),
        objectives=objectives,
        participations=len(rows),
        won_glitches=len({win["glitch"] for win in wins if win["glitch"]}),
        hosts=sum(hosted for hosted, _ in rows),
    )


def _natural_crossing(session: Session, event: SeasonEvent, ordinal: int) -> None:
    key = _MILESTONES.get(ordinal)
    season = event.season
    if key is None or not progress.claim(session, season.id, "trophy_crossing", key):
        return
    eligible = session.scalars(
        select(SeasonGameParticipant.player_id)
        .join(
            SeasonGameCompletion,
        )
        .where(
            SeasonGameParticipant.season_id == season.id,
            SeasonGameCompletion.ordinal <= ordinal,
        )
        .distinct()
        .order_by(SeasonGameParticipant.player_id)
    )
    for player_id in list(eligible):
        award = TrophyAward(key, f"natural:{ordinal}", event.event.occurred_at)
        grant(session, season, player_id, award)


def on_event(session: Session, event: SeasonEvent) -> None:
    """Earn envelopes and gameplay trophies after the tagged completion is recorded."""
    if event.season.run_id != RUN_ID or event.completion is None:
        return
    season_id = event.season.id
    affected = set(event.new_participants)
    winner = event.event.actor_id if event.first_win else None
    if winner is not None:
        affected.add(winner)
        progress.save_progress(
            session,
            winner,
            _WIN,
            f"{season_id}:{event.game.id}",
            {
                "early": event.event.data.get("stage") in (1, 2),
                "glitch": event.game.glitch_key,
            },
        )
    for player_id in sorted(affected):
        if player_id in event.new_participants:
            earn(session, season_id, player_id)
        award_progress(
            session,
            event.season,
            player_id,
            _play_stats(session, season_id, player_id),
            event.event.occurred_at,
        )
    if event.first_completion:
        _natural_crossing(session, event, event.completion.ordinal)


def on_close(
    session: Session,
    season: SeasonSchedule,
    ranks: Mapping[int, int],
    now: datetime,
) -> None:
    """Grant the final cabinet trophies after standings freeze and before conversion."""
    if season.run_id != RUN_ID:
        return
    participant = SeasonGameParticipant
    played = set(
        session.scalars(
            select(participant.player_id)
            .where(
                participant.season_id == season.id,
            )
            .distinct()
        )
    )
    tips = _tip_counts(session, season)
    totals: dict[int, TrophyProgress] = {}
    for player_id in sorted(played):
        stats = _play_stats(session, season.id, player_id)
        award_progress(session, season, player_id, stats, now)
        totals[player_id] = TrophyProgress(
            early_wins=stats.early_wins,
            hosts=stats.hosts,
            tip_recipients=tips.get(player_id, 0),
        )
    for player_id, key in closing_awards(totals, ranks):
        grant(session, season, player_id, TrophyAward(key, "final_standings", now))
