"""Add season completions, feature state and gift envelopes.

Revision ID: 71e92c4abf06
Revises: f2c7a9d4e1b8
"""

import sqlalchemy as sa
from alembic import op

revision = "71e92c4abf06"
down_revision = "f2c7a9d4e1b8"
branch_labels = None
depends_on = None


def _season_id(*, primary_key: bool = True) -> sa.Column:
    return sa.Column(
        "season_id",
        sa.Integer(),
        sa.ForeignKey("season_schedule.id"),
        primary_key=primary_key,
        nullable=False,
    )


def _namespace() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("kind", sa.String(24), primary_key=True),
        sa.Column("key", sa.String(96), primary_key=True),
    )


def _completions() -> None:
    op.create_table(
        "season_game_completions",
        _season_id(),
        sa.Column(
            "game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=False),
        sa.Column("first_win_at", sa.DateTime()),
    )
    op.create_index(
        "uq_season_completion_ordinal",
        "season_game_completions",
        ["season_id", "ordinal"],
        unique=True,
    )
    op.create_table(
        "season_game_participants",
        sa.Column("season_id", sa.Integer(), primary_key=True),
        sa.Column("game_id", sa.Integer(), primary_key=True),
        sa.Column(
            "player_id",
            sa.BigInteger(),
            sa.ForeignKey("players.telegram_user_id"),
            primary_key=True,
        ),
        sa.Column("hosted", sa.Boolean(), nullable=False),
        sa.Column("companion_key", sa.String(96)),
        sa.ForeignKeyConstraint(
            ["season_id", "game_id"],
            ["season_game_completions.season_id", "season_game_completions.game_id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_season_participants_player", "season_game_participants", ["player_id", "season_id"]
    )


def _gifts() -> None:
    op.create_table(
        "season_gifts",
        sa.Column("id", sa.Integer(), primary_key=True),
        _season_id(primary_key=False),
        sa.Column(
            "sender_id",
            sa.BigInteger(),
            sa.ForeignKey("players.telegram_user_id"),
            nullable=False,
        ),
        sa.Column("recipient_id", sa.BigInteger(), sa.ForeignKey("players.telegram_user_id")),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("source_key", sa.String(96), nullable=False),
        sa.Column("item_id", sa.String(96)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("opened_at", sa.DateTime()),
        sa.Column("outcome", sa.JSON()),
    )
    op.create_index(
        "uq_season_gift_source", "season_gifts", ["season_id", "source", "source_key"], unique=True
    )
    op.create_index("ix_season_gift_recipient", "season_gifts", ["recipient_id", "opened_at"])
    op.create_index("ix_season_gifts_sender_id", "season_gifts", ["sender_id"])


def upgrade() -> None:
    """Add nullable game fields and tables for seasonal feature state."""
    op.add_column("games", sa.Column("glitch_key", sa.String(96)))
    op.add_column("games", sa.Column("glitch_seed", sa.BigInteger()))
    op.add_column("games", sa.Column("season_companions", sa.JSON()))
    _completions()
    _gifts()
    op.create_table(
        "season_claims",
        _season_id(),
        *_namespace(),
        sa.Column("claimed_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "season_snapshots",
        _season_id(),
        *_namespace(),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "player_progress",
        sa.Column(
            "player_id",
            sa.BigInteger(),
            sa.ForeignKey("players.telegram_user_id"),
            primary_key=True,
        ),
        *_namespace(),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_player_progress_kind_key", "player_progress", ["kind", "key"])


def downgrade() -> None:
    """Drop feature state before removing the optional game fields."""
    op.drop_table("player_progress")
    op.drop_table("season_snapshots")
    op.drop_table("season_claims")
    op.drop_table("season_gifts")
    op.drop_table("season_game_participants")
    op.drop_table("season_game_completions")
    op.drop_column("games", "season_companions")
    op.drop_column("games", "glitch_seed")
    op.drop_column("games", "glitch_key")
