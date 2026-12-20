"""Persistence for Marathon chapters and album ownership through Core."""

from datetime import datetime, time

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import (
    CurrencyReason,
    EventType,
    ItemSource,
    OutboxKind,
    SeasonStatus,
)
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import (
    SeasonGameCompletion,
    SeasonGameParticipant,
    SeasonSnapshot,
)
from nani_pix_bot.seasons.definition import SnapshotGoalKind
from nani_pix_bot.seasons.newyear_story import REWARD_ITEMS
from nani_pix_bot.services import settings
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.events import as_utc
from nani_pix_bot.services.seasons import (
    dispatch,
    event_day,
    marathon,
    objectives,
    progress,
    story_awards,
)
from nani_pix_bot.services.seasons import ending_album as album
from nani_pix_bot.services.seasons.album_ownership import card_id as card_id
from nani_pix_bot.services.seasons.album_ownership import holdings
from nani_pix_bot.services.seasons.album_ownership import owned_cards as owned_cards
from nani_pix_bot.services.seasons.dispatch import SeasonEvent
from nani_pix_bot.services.seasons.story_content import RUN_ID

_CHAPTER = "marathon_chapter"
_NATURAL = "marathon_natural"


def archives(session: Session) -> tuple[SeasonSchedule, ...]:
    """List started schedules with the newest first, including closed ones."""
    statement = (
        select(SeasonSchedule)
        .where(SeasonSchedule.run_id == RUN_ID, SeasonSchedule.started_at.is_not(None))
        .order_by(SeasonSchedule.started_at.desc(), SeasonSchedule.id.desc())
    )
    return tuple(session.scalars(statement))


def read_progress(session: Session, season_id: int, *, lock: bool = False) -> marathon.Progress:
    """Read the real completion count and permanent chapter grants."""
    result, scene = SeasonGameCompletion, SeasonSnapshot
    count = (
        select(result.ordinal)
        .where(result.season_id == season_id)
        .order_by(result.ordinal.desc())
        .limit(1)
    )
    chapters = select(scene.key).where(scene.season_id == season_id, scene.kind == _CHAPTER)
    if lock:
        count, chapters = count.with_for_update(), chapters.with_for_update()
    return marathon.Progress(
        session.scalar(count) or 0, frozenset(int(key) for key in session.scalars(chapters))
    )


def _contributors(session: Session, season_id: int, through: int) -> tuple[int, ...]:
    result, person = SeasonGameCompletion, SeasonGameParticipant
    statement = (
        select(person.player_id)
        .join(result, (result.season_id == person.season_id) & (result.game_id == person.game_id))
        .where(person.season_id == season_id, result.ordinal <= through)
        .with_for_update()
    )
    return tuple(sorted(set(session.scalars(statement))))


def _grant(
    session: Session, season: SeasonSchedule, player_id: int, item_id: str, source: str
) -> None:
    inventory.grant(session, player_id, inventory.ItemGrant(item_id, ItemSource(source), season.id))


def _natural(session: Session, season: SeasonSchedule, result: SeasonGameCompletion) -> None:
    if result.ordinal not in (80, 150):
        return
    players = _contributors(session, season.id, result.ordinal)
    snapshot = {"games": result.ordinal, "game_id": result.game_id, "contributors": list(players)}
    if not progress.snapshot(session, season.id, _NATURAL, str(result.ordinal), snapshot):
        return
    award = marathon.natural_award(result.ordinal, players)
    if award is None:
        return
    for player_id in award.players:
        if award.coins:
            player = session.get_one(Player, player_id)
            entry = wallet.LedgerEntry(
                CurrencyReason.SEASON_GOAL, season_id=season.id, game_id=result.game_id, coins=True
            )
            wallet.credit(session, player, award.coins, entry)
        for item in award.items:
            source = "trophy" if item in ("marathon_medal", "true_ending_crystal") else "story"
            _grant(session, season, player_id, f"{RUN_ID}/{REWARD_ITEMS[item].key}", source)


def _release(
    session: Session, season_id: int, status: marathon.Progress, now: datetime
) -> tuple[marathon.Release, ...]:
    day = as_utc(now).astimezone(settings.get_group_timezone(session)).date()
    posts = marathon.releases(status, day)
    for post in posts:
        for chapter in post.chapters:
            progress.snapshot(session, season_id, _CHAPTER, str(chapter), {"games": status.games})
        session.add(
            AnnouncementOutbox(
                kind=OutboxKind.MARATHON_STORY,
                payload={
                    "season_id": season_id,
                    "chapters": list(post.chapters),
                    "recap": post.recap,
                },
            )
        )
        logger.info(
            "queued Marathon chapters {chapters}", season_id=season_id, chapters=post.chapters
        )
    return posts


def advance(
    session: Session,
    season: SeasonSchedule,
    now: datetime,
    completion: story_awards.Completion | None = None,
) -> None:
    """Settle calendar releases and album grants in the caller's transaction."""
    if season.run_id != RUN_ID:
        return
    locked = progress.lock_season(session, season.id)
    if locked is None or locked.status not in (SeasonStatus.ACTIVE, SeasonStatus.CLOSING):
        return
    season = locked
    status = read_progress(session, season.id, lock=True)
    released = _release(session, season.id, status, now)
    new_chapters = frozenset(chapter for post in released for chapter in post.chapters)
    newcomers = completion.new_participants if completion else frozenset()
    players = (
        _contributors(session, season.id, status.games) if album.shared_cards(new_chapters) else ()
    )
    updated = marathon.Progress(status.games, status.chapters | new_chapters)
    owned = holdings(session, season.id, tuple(sorted(set(players) | newcomers)), lock=True)
    for player_id, award in story_awards.card_awards(updated, released, owned, completion).items():
        for number in award.shared + award.personal:
            _grant(session, season, player_id, card_id(number), "album")
        for item in award.rewards:
            _grant(session, season, player_id, f"{RUN_ID}/{REWARD_ITEMS[item].key}", "album")
        player = session.get_one(Player, player_id)
        game_id = completion.game_id if completion is not None else None
        counts = {SnapshotGoalKind.ALBUM_CARDS: len(owned_cards(session, season.id, player_id))}
        objectives.sync_progress(session, season, player, objectives.Progress(counts, game_id))


def on_event(session: Session, event: SeasonEvent) -> None:
    """Apply Core's new completion and participation entitlements."""
    result = event.completion
    if result is None and event.event.event_type is not EventType.GAME_ACTIVATED:
        return
    now = event.event.occurred_at
    event_day.enqueue_due(session, event.season, now)
    if result is None:
        return
    tz = settings.get_group_timezone(session)
    completion = story_awards.Completion(
        result.game_id,
        as_utc(result.completed_at).astimezone(tz).date(),
        frozenset(event.new_participants),
    )
    if event.first_completion:
        _natural(session, event.season, result)
    advance(session, event.season, now, completion)


def register() -> None:
    """Register this story handler once with the seasonal dispatcher."""
    dispatch.register(RUN_ID, on_event)


def next_boundary(session: Session, season: SeasonSchedule, now: datetime) -> datetime | None:
    """Wake the lifecycle at local midnight even if no game finishes there."""
    if season.run_id != RUN_ID:
        return None
    tz = settings.get_group_timezone(session)
    for day in (marathon.NEW_YEAR, marathon.CATCH_UP):
        boundary = datetime.combine(day, time.min, tz)
        if boundary > as_utc(now):
            return boundary
    return None
