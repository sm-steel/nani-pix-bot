"""add New Year transitions to the reveal slot

Revision ID: 91d7a24cb5f0
Revises: 71e92c4abf06
"""

import sqlalchemy as sa
from alembic import op

revision = "91d7a24cb5f0"
down_revision = "71e92c4abf06"
branch_labels = None
depends_on = None

_PREVIOUS = (
    "IRIS", "TILE_FLIP", "RIPPLE", "GLITCH", "SHATTER", "SPRING_BREEZE", "BLOSSOM_BRANCH",
    "CANDLE_SNUFF", "NIGHT_PARADE", "GASHADOKURO_RISE",
)  # fmt: skip
_NEWYEAR = ("CHANNEL_SWITCH", "FILM_STRIP", "PROJECTOR", "MANGA_PANELS", "CURTAIN_CALL")


def _resize(old: tuple[str, ...], new: tuple[str, ...]) -> None:
    op.alter_column(
        "reveal_video",
        "effect",
        existing_type=sa.Enum(*old, name="revealeffect"),
        type_=sa.Enum(*new, name="revealeffect"),
        existing_nullable=False,
    )


def upgrade() -> None:
    """Append the New Year values to MariaDB's native enum."""
    _resize(_PREVIOUS, _PREVIOUS + _NEWYEAR)


def downgrade() -> None:
    """Discard a slot the older renderer cannot read so startup can rebuild it."""
    slot = sa.table("reveal_video", sa.column("effect", sa.String()))
    op.execute(slot.delete().where(slot.c.effect.in_(_NEWYEAR)))
    _resize(_PREVIOUS + _NEWYEAR, _PREVIOUS)
