"""Private category views for the New Year achievement gallery."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import cast

from loguru import logger
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session
from telegram import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import PREFIX
from nani_pix_bot.commands.helpers.keyboards import tab_button
from nani_pix_bot.commands.helpers.rich import RichTarget, md_escape, send_rich
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.enums import Rarity, SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.achievements import names, newyear
from nani_pix_bot.services.achievements.definitions import next_threshold
from nani_pix_bot.services.achievements.newyear_catalogue import CATEGORIES, RUN_ID, SLOTS, Slot
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR

_COLORS = {Rarity.BRONZE: "#ce946c", Rarity.SILVER: "#ced9f3", Rarity.GOLD: "#ffd27a"}


@dataclass(frozen=True)
class _Entry:
    slot: Slot
    grants: Sequence[AchievementGrant]
    value: int

    @property
    def hidden(self) -> bool:
        return self.slot.definition.hidden and not self.grants

    @property
    def latest(self) -> AchievementGrant | None:
        """The highest earned tier, if any."""
        return max(self.grants, key=lambda grant: grant.tier) if self.grants else None


def season_id(session: Session) -> int | None:
    """The New Year schedule, including its archived gallery once ended."""
    stmt = (
        select(SeasonSchedule.id)
        .where(
            SeasonSchedule.run_id == RUN_ID,
            SeasonSchedule.status.in_(
                (SeasonStatus.ACTIVE, SeasonStatus.CLOSING, SeasonStatus.ENDED)
            ),
        )
        .order_by(SeasonSchedule.id.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def _label(category: str, lang: str) -> str:
    return i18n.t(f"newyear_achievements.category.{category}", lang)


def _category(index: int) -> str:
    return CATEGORIES[index] if index in range(len(CATEGORIES)) else CATEGORIES[0]


def button(lang: str) -> InlineKeyboardButton:
    """Entry point from the existing achievements browser."""
    return InlineKeyboardButton(
        i18n.t("newyear_achievements.title", lang), callback_data=f"{PREFIX}n:0"
    )


def _back_button(owner_id: int, lang: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        i18n.t("newyear_achievements.back", lang), callback_data=f"{PREFIX}v:{owner_id}:a:0"
    )


def _keyboard(owner_id: int, category: str, lang: str) -> InlineKeyboardMarkup:
    tabs = [
        tab_button(_label(key, lang), current=key == category, callback_data=f"{PREFIX}n:{i}")
        for i, key in enumerate(CATEGORIES)
    ]
    index = CATEGORIES.index(category)
    return InlineKeyboardMarkup(
        [
            tabs[:3],
            tabs[3:6],
            tabs[6:],
            [
                InlineKeyboardButton(
                    i18n.t("newyear_achievements.emblems", lang),
                    callback_data=f"{PREFIX}y:{index}",
                )
            ],
            [_back_button(owner_id, lang)],
        ]
    )


def _entries(
    session: Session, schedule_id: int, owner_id: int, category: str
) -> tuple[list[_Entry], list[AchievementGrant]]:
    grants = newyear.grants_for(session, schedule_id, owner_id)
    by_key: dict[str, list[AchievementGrant]] = {}
    for grant in grants:
        by_key.setdefault(grant.key, []).append(grant)
    values = newyear.progress_for(session, schedule_id, owner_id)
    entries = [
        _Entry(slot, by_key.get(slot.definition.key, ()), values.get(slot.key, 0))
        for slot in SLOTS
        if slot.category == category
    ]
    return entries, grants


def _actual(grants: Sequence[AchievementGrant], lang: str) -> str:
    return i18n.t(
        "newyear_achievements.actual",
        lang,
        points=sum(grant.points for grant in grants),
        reward=sum(grant.reward for grant in grants),
    )


def _row(entry: _Entry, lang: str) -> str:
    if entry.hidden:
        return f"- ◼ {md_escape(i18n.t('achievement.hidden', lang))}"
    defn = entry.slot.definition
    latest = entry.latest
    tier = latest.tier if latest is not None else 0
    name = md_escape(names.name(defn, tier, lang))
    condition = md_escape(names.description(defn, tier, lang))
    showcase = i18n.t("newyear_achievements.showcase", lang) if defn.pays_currency else ""
    progress = _actual(entry.grants, lang)
    if target := next_threshold(defn, tier):
        progress += " · " + i18n.t("achievements.next", lang, value=entry.value, target=target)
    return f"- **{name}**{showcase} · {condition}\n  {md_escape(progress)}"


def view(session: Session, owner: int, index: int, lang: str) -> tuple[str, InlineKeyboardMarkup]:
    """Render one gallery category, hiding names, art keys and unearned secret conditions."""
    category = _category(index)
    schedule_id = season_id(session)
    if schedule_id is None:
        text = md_escape(i18n.t("newyear_achievements.unavailable", lang))
        return text, InlineKeyboardMarkup([[_back_button(owner, lang)]])
    entries, grants = _entries(session, schedule_id, owner, category)
    total = sum(len(slot.definition.tiers) for slot in SLOTS)
    title = i18n.t("newyear_achievements.title", lang)
    player = players.display_name(session, owner)
    count = i18n.t(
        "newyear_achievements.count", lang, definitions=len(SLOTS), earned=len(grants), total=total
    )
    headers = [
        f"# 🎬 {md_escape(title)} · {md_escape(player)}",
        md_escape(f"{count} · {_actual(grants, lang)}"),
        f"## {md_escape(_label(category, lang))}",
    ]
    return "\n".join([*headers, *(_row(entry, lang) for entry in entries)]), _keyboard(
        owner, category, lang
    )


def tap(
    session: Session, viewer: int, fields: list[int | str], lang: str
) -> tuple[str, InlineKeyboardMarkup]:
    """Switch category within the private gallery."""
    index = cast(int, fields[0])
    logger.info("browsed New Year achievements", category=_category(index))
    return view(session, viewer, index, lang)


async def open_gallery(message: Message, context: ContextTypes.DEFAULT_TYPE, user_id: int) -> None:
    """Open the current or archived New Year gallery from its DM deep link."""
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        text, markup = view(session, user_id, 0, lang)
    logger.info("opened the New Year achievements gallery")
    await send_rich(context.bot, RichTarget(message.chat_id), text, markup)


def _emblem(entry: _Entry) -> Image.Image:
    tile = Image.new("RGBA", (144, 144), "#27273d")
    draw = ImageDraw.Draw(tile)
    if entry.hidden:
        draw.ellipse((26, 26, 118, 118), fill="#171724")
        return tile
    latest = entry.latest
    color = _COLORS.get(Rarity(latest.rarity), "#797990") if latest is not None else "#797990"
    draw.ellipse((15, 15, 129, 129), outline=color, width=4)
    path = SEASON_ART_DIR / RUN_ID / "achievements" / f"{entry.slot.emblem}.png"
    try:
        with Image.open(path) as art:
            emblem = art.convert("RGBA")
            emblem.thumbnail((98, 98))
            tile.alpha_composite(emblem, ((144 - emblem.width) // 2, (144 - emblem.height) // 2))
    except OSError:
        draw.polygon(((72, 43), (101, 72), (72, 101), (43, 72)), fill=color)
    return tile


def _sheet(entries: Sequence[_Entry]) -> bytes:
    sheet = Image.new("RGB", (4 * 152, 2 * 152), "#1c1c2d")
    for i, entry in enumerate(entries):
        sheet.paste(_emblem(entry), (4 + 152 * (i % 4), 4 + 152 * (i // 4)))
    output = BytesIO()
    sheet.save(output, "PNG")
    return output.getvalue()


def _emblem_label(entry: _Entry, lang: str) -> str:
    if entry.hidden:
        return i18n.t("achievement.hidden", lang)
    latest = entry.latest
    title = names.name(entry.slot.definition, latest.tier if latest is not None else 0, lang)
    if latest is None:
        return title
    rarity = i18n.t(f"achievement.rarity.{Rarity(latest.rarity).value}", lang)
    return f"{title} ({rarity})"


async def show_emblems(
    query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, fields: list[int | str]
) -> None:
    """Send the selected category's emblem sheet in DM."""
    owner, index = query.from_user.id, cast(int, fields[0])
    category = _category(index)
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        schedule_id = season_id(session)
        entries = _entries(session, schedule_id, owner, category)[0] if schedule_id else None
    if entries is None:
        await context.bot.send_message(
            chat_id=owner, text=i18n.t("newyear_achievements.unavailable", lang)
        )
        return
    tiles = [_emblem_label(entry, lang) for entry in entries]
    image = await asyncio.to_thread(_sheet, entries)
    await context.bot.send_photo(
        chat_id=query.from_user.id,
        photo=image,
        caption=f"{_label(category, lang)}\n" + " · ".join(tiles),
    )
    logger.info("opened New Year achievement emblems", owner_id=owner, category=category)
