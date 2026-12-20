"""Season results and permanent feature state."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, ForeignKeyConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from nani_pix_bot.models.base import Base

KIND_LENGTH = 24
CONTENT_KEY_LENGTH = 96


def _now() -> datetime:
    return datetime.now(UTC)


class SeasonGameCompletion(Base):
    """The natural ordinal and timestamps of completion and first win."""

    __tablename__ = "season_game_completions"
    __table_args__ = (Index("uq_season_completion_ordinal", "season_id", "ordinal", unique=True),)

    season_id: Mapped[int] = mapped_column(ForeignKey("season_schedule.id"), primary_key=True)
    game_id: Mapped[int] = mapped_column(
        ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    ordinal: Mapped[int]
    completed_at: Mapped[datetime]
    first_win_at: Mapped[datetime | None] = mapped_column(default=None)


class SeasonGameParticipant(Base):
    """A human host or guesser credited once when a tagged game ends."""

    __tablename__ = "season_game_participants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["season_id", "game_id"],
            ["season_game_completions.season_id", "season_game_completions.game_id"],
            ondelete="CASCADE",
        ),
        Index("ix_season_participants_player", "player_id", "season_id"),
    )

    season_id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("players.telegram_user_id"), primary_key=True
    )
    hosted: Mapped[bool]
    companion_key: Mapped[str | None] = mapped_column(String(CONTENT_KEY_LENGTH), default=None)


class SeasonClaim(Base):
    """Once-only claim within a schedule and source namespace."""

    __tablename__ = "season_claims"

    season_id: Mapped[int] = mapped_column(ForeignKey("season_schedule.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(KIND_LENGTH), primary_key=True)
    key: Mapped[str] = mapped_column(String(CONTENT_KEY_LENGTH), primary_key=True)
    claimed_at: Mapped[datetime] = mapped_column(default=_now)


class PlayerProgress(Base):
    """Permanent feature state by player and stable content key."""

    __tablename__ = "player_progress"
    __table_args__ = (Index("ix_player_progress_kind_key", "kind", "key"),)

    player_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("players.telegram_user_id"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(KIND_LENGTH), primary_key=True)
    key: Mapped[str] = mapped_column(String(CONTENT_KEY_LENGTH), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class SeasonSnapshot(Base):
    """Frozen replay inputs for a scheduled run."""

    __tablename__ = "season_snapshots"

    season_id: Mapped[int] = mapped_column(ForeignKey("season_schedule.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(KIND_LENGTH), primary_key=True)
    key: Mapped[str] = mapped_column(String(CONTENT_KEY_LENGTH), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class SeasonGift(Base):
    """One envelope, deduplicated by the source action within its season."""

    __tablename__ = "season_gifts"
    __table_args__ = (
        Index("uq_season_gift_source", "season_id", "source", "source_key", unique=True),
        Index("ix_season_gift_recipient", "recipient_id", "opened_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("season_schedule.id"))
    sender_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("players.telegram_user_id"), index=True
    )
    recipient_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("players.telegram_user_id"), default=None
    )
    source: Mapped[str] = mapped_column(String(KIND_LENGTH))
    source_key: Mapped[str] = mapped_column(String(CONTENT_KEY_LENGTH))
    item_id: Mapped[str | None] = mapped_column(String(CONTENT_KEY_LENGTH), default=None)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    opened_at: Mapped[datetime | None] = mapped_column(default=None)
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
