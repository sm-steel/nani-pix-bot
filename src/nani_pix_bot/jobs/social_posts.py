"""Render companion and friendship updates for the game topic."""

from sqlalchemy.orm import Session

from nani_pix_bot.jobs.post import Post
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.services import i18n
from nani_pix_bot.services.ny27_social import art as companion_art
from nani_pix_bot.services.ny27_social import display as companion_display


def render(session: Session, row: AnnouncementOutbox, lang: str) -> Post:
    counts = {
        key: sum(len(change[key]) for change in row.payload.values()) for key in ("items", "levels")
    }
    looks = (
        companion_display.active(session, player, companion_art.Pose.HAPPY)
        for player in sorted(map(int, row.payload))
    )
    visible = next((look for look in looks if look is not None), None)
    image = companion_art.gallery_art(visible) if visible is not None else None
    return Post((row.id,), i18n.t("social.summary", lang, **counts), photo=image)
