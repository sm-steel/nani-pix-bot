"""Render Marathon outbox rows as scenes or linked catch-up recaps."""

from sqlalchemy.orm import Session

from nani_pix_bot.jobs.post import Post
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.seasons import story_content, story_media
from nani_pix_bot.services.seasons.story_content import ASSETS


def render(_session: Session, row: AnnouncementOutbox, lang: str) -> Post:
    """Render a persisted outbox payload, with dialogue if the art is absent."""
    chapters = tuple(sorted(row.payload["chapters"]))
    season_id = row.payload["season_id"]
    scenes = tuple(story_content.scene(chapter, lang) for chapter in chapters)
    titles = tuple(
        t("marathon.episode", lang, chapter=chapter, title=scene.title)
        for chapter, scene in zip(chapters, scenes, strict=True)
    )
    links = tuple(
        (title, f"ny_e_{season_id}_{chapter}")
        for chapter, title in zip(chapters, titles, strict=True)
    )
    if row.payload["recap"]:
        return Post((row.id,), "\n".join((t("marathon.recap", lang), *titles)), deep_links=links)
    scene = scenes[0]
    return Post(
        (row.id,),
        "\n".join((titles[0], "", *scene.lines)),
        photo=story_media.photo(ASSETS, scene.asset),
        deep_links=links,
    )
