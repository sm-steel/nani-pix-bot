"""The New Year's All-Nighter posts sent through the season outbox."""

from nani_pix_bot.jobs.post import Post
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import OutboxKind
from nani_pix_bot.seasons.definition import SeasonRun
from nani_pix_bot.seasons.mechanics import EventDay
from nani_pix_bot.services import i18n, mascot
from nani_pix_bot.services.cards import SeasonBanner, season_background


def _greeting_stamp(costume: str | None) -> bytes | None:
    art = mascot.pose_path(mascot.Pose.WIN, costume)
    if not art.is_file():
        art = mascot.pose_path(mascot.Pose.WIN)
    return art.read_bytes() if art.is_file() else None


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
    background = season_background(run.run_id)
    banner = SeasonBanner(
        headline=name,
        title=run.name(lang),
        subtitle="",
        stamp=_greeting_stamp(run.mascot_costume) if background is None else None,
        palette=run.palette,
    )
    return Post(
        (row.id,),
        "\n\n".join(lines),
        banner,
        background=background,
    )
