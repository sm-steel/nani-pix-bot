from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from nani_pix_bot.models.base import Base


class NewYearAchievementAction(Base):
    """Run-scoped evidence from a settled game or a finalized player action."""

    __tablename__ = "newyear_achievement_actions"

    season_id: Mapped[int] = mapped_column(ForeignKey("season_schedule.id"), primary_key=True)
    origin: Mapped[str] = mapped_column(String(96), primary_key=True)
    game_ordinal: Mapped[int | None] = mapped_column(default=None)
    evidence: Mapped[dict[str, dict[str, int | list[str]]]] = mapped_column(JSON)
