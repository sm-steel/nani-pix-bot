"""Store catalogue clue metadata and purchased reveals.

Revision ID: 2d9a7c4f1b6e
Revises: 91d7a24cb5f0
"""

import sqlalchemy as sa
from alembic import op

revision = "2d9a7c4f1b6e"
down_revision = "91d7a24cb5f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Keep both payloads optional for existing rows."""
    op.add_column("games", sa.Column("clue_metadata", sa.JSON(), nullable=True))
    op.add_column("clue_purchases", sa.Column("reveal", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop the stored clue payloads."""
    op.drop_column("clue_purchases", "reveal")
    op.drop_column("games", "clue_metadata")
