"""Freeze private finale postcard inputs in the closing season transaction."""

from datetime import datetime
from importlib import import_module
from importlib.util import find_spec
from typing import Any

from loguru import logger
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import EquippedItem, OwnedItem
from nani_pix_bot.models.enums import GameStatus, ItemSource, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonPass, SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameParticipant, SeasonSnapshot
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.definition import RewardKind
from nani_pix_bot.services.cards.finale_postcard import friendship_leader
from nani_pix_bot.services.cosmetics.profile import _tier_number
from nani_pix_bot.services.seasons import progress

RUN_ID = "newyear_1"
_KIND = "finale_postcard"
_VISUAL_SOURCES = (ItemSource.TROPHY, ItemSource.FRIENDSHIP, ItemSource.ALBUM)
_VISUAL_PREFIXES = tuple(f"{RUN_ID}/{slot}." for slot in ("trophy", "portrait", "album_card"))


def _data(session: Session, owner: int, kind: str, key: str) -> dict[str, Any]:
    row = progress.get_progress(session, owner, kind, key)
    return row.data if row is not None else {}


def _keepsake(session: Session, owner: int, season_id: int) -> str | None:
    items = session.scalars(
        select(OwnedItem.item_id)
        .where(
            OwnedItem.player_id == owner,
            OwnedItem.season_id == season_id,
            OwnedItem.source.in_(_VISUAL_SOURCES),
        )
        .order_by(OwnedItem.acquired_at.desc(), OwnedItem.id.desc())
    )
    return next((item for item in items if item.startswith(_VISUAL_PREFIXES)), None)


def _premium_seal(session: Session, owner: int, season: SeasonSchedule) -> bool:
    run = registry.get(season.run_id)
    claim = session.get(SeasonPass, (season.id, owner))
    if run is None or claim is None:
        return False
    tier = _tier_number(run, RewardKind.STAMP_PLUS, premium=True)
    return tier is not None and claim.premium_claimed >= tier


def _selection(session: Session, owner: int, season: SeasonSchedule) -> dict[str, Any]:
    player = session.get_one(Player, owner)
    friend = friendship_leader(_data(session, owner, "friendship", "club"))
    equipped = session.execute(
        select(EquippedItem.slot, EquippedItem.item_id).where(EquippedItem.player_id == owner)
    )
    return {
        "name": player.first_name or (f"@{player.username}" if player.username else ""),
        "friend": friend.value if friend is not None else None,
        "equipped": dict(equipped.tuples().all()),
        "companion": _data(session, owner, "equipment", "companion"),
        "keepsake": _keepsake(session, owner, season.id),
        "seal_plus": _premium_seal(session, owner, season),
    }


def freeze_postcards(session: Session, season: SeasonSchedule) -> None:
    """Keep one private replay snapshot per credited participant in the New Year run."""
    if season.run_id != RUN_ID:
        return
    person = SeasonGameParticipant
    won_round = (Game.winner_id == person.player_id) & (Game.status == GameStatus.WON)
    rows = session.execute(
        select(
            person.player_id,
            func.count(),
            func.sum(case((person.hosted, 1), else_=0)),
            func.sum(case((won_round, 1), else_=0)),
        )
        .join(Game, Game.id == person.game_id)
        .where(person.season_id == season.id)
        .group_by(person.player_id)
    ).all()
    created = 0
    for owner, played, hosted, won in rows:
        details = _selection(session, owner, season)
        # MariaDB returns Decimal for SUM over integer expressions.
        details.update(played=int(played), hosted=int(hosted), won=int(won))
        created += progress.snapshot(session, season.id, _KIND, str(owner), details)
    logger.info("froze {count} private finale postcards", count=created, season_id=season.id)


def freeze_archive(session: Session, season: SeasonSchedule, now: datetime) -> None:
    """Finalize the postcard records and the room replay in the same transaction."""
    if season.run_id != RUN_ID:
        return
    freeze_postcards(session, season)
    rooms = "nani_pix_bot.services.rooms"
    if find_spec(rooms) is not None:
        import_module(f"{rooms}.integration").finalize_clubroom(session, season, now)


def archived_season(session: Session) -> SeasonSchedule | None:
    """Return the finished New Year run, if the archive has opened."""
    return session.scalar(
        select(SeasonSchedule)
        .where(SeasonSchedule.run_id == RUN_ID, SeasonSchedule.status == SeasonStatus.ENDED)
        .order_by(SeasonSchedule.end_at.desc(), SeasonSchedule.id.desc())
        .limit(1)
    )


def snapshot_for_player(session: Session, season_id: int, owner: int) -> dict[str, Any] | None:
    """Read only this owner's card for a finalized New Year archive."""
    season = archived_season(session)
    if season is None or season.id != season_id:
        return None
    row = session.get(SeasonSnapshot, (season_id, _KIND, str(owner)))
    return row.data if row is not None else None
