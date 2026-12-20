"""The New Year's All-Nighter posts sent through the season outbox."""

from nani_pix_bot.jobs.post import Post
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import OutboxKind
from nani_pix_bot.seasons.definition import SeasonRun
from nani_pix_bot.seasons.mechanics import EventDay
from nani_pix_bot.services import i18n
from nani_pix_bot.services.cards import SeasonBanner, season_background


def render(row: AnnouncementOutbox, run: SeasonRun, event: EventDay, lang: str, tz: str) -> Post:
    """Render the midnight greeting or the end of the calendar-day rules."""
    name = event.names.get(lang) or event.names["EN"]
    if row.kind == OutboxKind.EVENT_DAY_END:
        return Post((row.id,), i18n.t("all_nighter.end", lang, name=name))
    lines = [
        i18n.t("all_nighter.start", lang, name=name),
        i18n.t("all_nighter.rules", lang, tz=tz, multiplier=event.coin_multiplier),
        i18n.t("all_nighter.hina", lang),
        i18n.t("all_nighter.souta", lang),
    ]
    return Post(
        (row.id,),
        "\n\n".join(lines),
        SeasonBanner(headline=name, title=run.name(lang), subtitle="", palette=run.palette),
        background=season_background(run.run_id),
    )
