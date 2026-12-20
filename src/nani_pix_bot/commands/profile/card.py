"""One player's profile card as a photo and caption, shared by /profile and
the card's ◀ ▶ / player-list buttons."""

import asyncio

from sqlalchemy.orm import Session
from telegram.ext import ContextTypes

from nani_pix_bot.commands.season_entries import entries
from nani_pix_bot.db import session_scope
from nani_pix_bot.jobs.avatars import fetch_avatar
from nani_pix_bot.services import i18n
from nani_pix_bot.services.cards import render_profile_card
from nani_pix_bot.services.cosmetics import flair, profile


def _caption(view: profile.ProfileView, headline: str, lang: str) -> str:
    if view.title:
        headline = f"{headline} · {view.title}"
    text = i18n.t(
        "profile.caption",
        lang,
        headline=headline,
        seasons=view.seasons_played,
        owned=view.cosmetics_owned,
    )
    if view.companion is not None:
        name = i18n.t(f"social.pet.{view.companion.key}.name", lang)
        text += "\n" + i18n.t("social.profile_pet", lang, name=name)
    if view.trophy:
        name = i18n.t(f"trophies.name.{view.trophy}", lang)
        text += "\n" + i18n.t("trophies.pin", lang, trophy=name)
    return text


def load(session: Session, player_id: int, lang: str) -> tuple[profile.ProfileView, str]:
    """The profile and its caption headline (the name with flair)."""
    view = profile.build(session, player_id, lang)
    return view, flair.named(session, player_id, view.name)


def _showcase(context: ContextTypes.DEFAULT_TYPE, player_id: int, lang: str) -> list[str]:
    offered = entries(context)
    if not offered:
        return []
    lines = []
    with session_scope(context.bot_data["session_factory"]) as session:
        for name in ("companions", "trophies"):
            entry = offered.get(name)
            if entry is not None and entry.profile_label is not None:
                label = entry.profile_label(session, player_id, lang)
                if label:
                    lines.append(i18n.t(f"season_nav.profile.{name}", lang, label=label))
    return lines


async def photo(
    context: ContextTypes.DEFAULT_TYPE, view: profile.ProfileView, headline: str, lang: str
) -> tuple[bytes, str]:
    """The rendered card and its caption."""
    avatar = await fetch_avatar(context.bot, view.player_id, context.bot_data["session_factory"])
    png = await asyncio.to_thread(
        render_profile_card, profile.card(view, lang), avatar, view.banner
    )
    lines = [_caption(view, headline, lang), *_showcase(context, view.player_id, lang)]
    return png, "\n".join(lines)
