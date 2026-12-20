"""Compact topic digests, with a link to each reader's private gallery."""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.jobs.post import Post
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.services import i18n, players
from nani_pix_bot.services.achievements import outbox
from nani_pix_bot.services.achievements.newyear_catalogue import GALLERY_PAYLOAD

_PLAYER_LIMIT = 8


def render(session: Session, row: AnnouncementOutbox, lang: str) -> Post:
    """Bundle New Year tiers across players and event IDs for a completed game."""
    rows = outbox.pending_newyear_game(session, row.batch_id) if row.batch_id is not None else [row]
    ids = {grant_id for entry in rows for grant_id in entry.payload["grant_ids"]}
    grants = list(session.scalars(select(AchievementGrant).where(AchievementGrant.id.in_(ids))))
    counts = Counter(grant.player_id for grant in grants)
    lines = [i18n.t("newyear_achievements.digest", lang, tiers=len(grants), players=len(counts))]
    for player_id, count in counts.most_common(_PLAYER_LIMIT):
        name = players.display_name(session, player_id)
        lines.append(f"{name} · {count}")
    if len(counts) > _PLAYER_LIMIT:
        lines.append(i18n.t("newyear_achievements.more", lang, count=len(counts) - _PLAYER_LIMIT))
    return Post(
        tuple(entry.id for entry in rows),
        "\n".join(lines) if grants else "",
        dm_payload=GALLERY_PAYLOAD,
    )
