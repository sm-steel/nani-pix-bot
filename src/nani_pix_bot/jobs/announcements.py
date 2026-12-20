"""Posts announcement_outbox rows into the game topic (spec §3, §6, §7): one
repeating job, id order, nothing during quiet hours (rows simply wait), a
row that keeps failing is given up after outbox.MAX_ATTEMPTS. Each post is
an image card with its text as caption; three or more unlocks from the
same event go out as one album; a card that can't be drawn goes out as
text. Durable rows are why this needs no restart re-arming beyond starting
the job in app.py's _post_init (plan clarification 3). Delivery is
at-least-once: a crash between the send and mark_posted re-posts that row."""

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session, sessionmaker
from telegram import InputMediaPhoto
from telegram.error import Forbidden, TelegramError
from telegram.ext import ContextTypes, JobQueue

from nani_pix_bot.db import session_scope
from nani_pix_bot.jobs import (
    goal_posts,
    hex_posts,
    newyear_achievement_posts,
    season_posts,
    story_posts,
)
from nani_pix_bot.jobs.avatars import fetch_avatar
from nani_pix_bot.jobs.post import Post, send_one, where
from nani_pix_bot.jobs.timers._shared import job_log_scope
from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.enums import OutboxKind, Rarity
from nani_pix_bot.services import i18n, players, quiet_hours, settings
from nani_pix_bot.services.achievements import catalogue, names, outbox, podium
from nani_pix_bot.services.cards import (
    GoalCard,
    PodiumCard,
    SeasonBanner,
    UnlockCard,
    load_background,
    podium_slot,
    render_goal_card,
    render_podium_card,
    render_season_banner,
    render_unlock_card,
    unlock_slot,
)
from nani_pix_bot.services.cosmetics import flair
from nani_pix_bot.services.ny27_social import art as companion_art
from nani_pix_bot.services.ny27_social import display as companion_display

OUTBOX_JOB_NAME = "announcement_outbox"
OUTBOX_POLL_SECONDS = 20
OUTBOX_BATCH = 20
ALBUM_MIN = 3
ALBUM_MAX = 10  # Telegram's album size limit


def _card_text(text: str) -> str:
    """Noto Sans has no 💠 glyph (the card draws its own diamond): drop it
    together with the space before it."""
    return re.sub(r"\s+", " ", re.sub(r"\s*💠", "", text)).strip()


def _unlock_post(session: Session, row: AnnouncementOutbox, lang: str) -> Post | None:
    granted = session.get(AchievementGrant, row.payload["grant_id"])
    if granted is None:
        return None
    defn = catalogue.get(granted.key)
    who = players.display_name(session, granted.player_id, unmasked=True)
    name = names.title(defn, granted.tier, granted.period_key, lang)
    desc = names.description(defn, granted.tier, lang)
    rarity = i18n.t(f"achievement.rarity.{granted.rarity}", lang)
    text = i18n.t(
        "achievement.unlocked",
        lang,
        player=flair.named(session, granted.player_id, who),
        name=name,
        desc=desc,
        rarity=rarity,
        reward=granted.reward,
        points=granted.points,
    )
    card = UnlockCard(
        headline=i18n.t("card.unlocked", lang),
        name=name,
        description=_card_text(desc),
        handle=players.image_name(session, granted.player_id, lang, who),
        reward=granted.reward,
        points_label=i18n.t("card.points", lang, points=granted.points),
        rarity_label=rarity,
        rarity=Rarity(granted.rarity),
        seed=granted.player_id,
    )
    return Post(
        (row.id,),
        text,
        card,
        (granted.player_id,),
        row.batch_id,
        unlock_slot(card.rarity),
    )


def _period_post(session: Session, row: AnnouncementOutbox, lang: str) -> Post | None:
    ptype, key = row.payload["period_type"], row.payload["period_key"]
    results = podium.results(session, ptype, key)
    if not results:
        return None
    label = names.period_label(key, lang)
    header = i18n.t(f"period.summary.{ptype}", lang, period=label)
    text = "\n".join([header, *podium.lines(session, results, lang)])
    card = podium.card(session, results, i18n.t(f"card.podium.{ptype}", lang, period=label), lang)
    return Post(
        (row.id,),
        text,
        card,
        tuple(r.player_id for r in results),
        background_slot=podium_slot(ptype),
    )


def _social_post(session: Session, row: AnnouncementOutbox, lang: str) -> Post:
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


RENDERERS: dict[OutboxKind, Callable[[Session, AnnouncementOutbox, str], Post | None]] = {
    OutboxKind.UNLOCK: _unlock_post,
    OutboxKind.NY27_UNLOCKS: newyear_achievement_posts.render,
    OutboxKind.PERIOD_SUMMARY: _period_post,
    OutboxKind.SOCIAL_SUMMARY: _social_post,
    OutboxKind.MARATHON_STORY: story_posts.render,
    **season_posts.RENDERERS,
    **hex_posts.RENDERERS,
    **goal_posts.RENDERERS,
}


def schedule_outbox_drain(job_queue: JobQueue | None) -> None:
    if job_queue is None:
        return
    job_queue.run_repeating(
        drain_outbox, interval=OUTBOX_POLL_SECONDS, first=OUTBOX_POLL_SECONDS, name=OUTBOX_JOB_NAME
    )


def _render(session: Session, row: AnnouncementOutbox, lang: str) -> Post | None:
    """One row's post, or None when it can't be rendered. Such a row is
    marked failed on its own, so it can't block the rows behind it —
    whatever the renderer raised."""
    try:
        post = RENDERERS[OutboxKind(row.kind)](session, row, lang)
    except Exception as exc:
        logger.opt(exception=True).error(
            "announcement {outbox_id} could not be rendered: {error!r}", outbox_id=row.id, error=exc
        )
        outbox.mark_failed(session, [row.id])
        return None
    return post or Post((row.id,), "")


def _collect(session_factory: sessionmaker[Session]) -> list[Post]:
    with session_scope(session_factory) as session:
        if quiet_hours.is_quiet(settings.get_quiet_hours(session), datetime.now(UTC)):
            logger.debug("quiet hours — announcements wait")
            return []
        lang = settings.get_language(session)
        posts = []
        collected: set[int] = set()
        for row in outbox.pending(session, OUTBOX_BATCH):
            if row.id in collected:
                continue
            post = _render(session, row, lang)
            if post is not None:
                posts.append(post)
                collected.update(post.row_ids)
        return posts


def _event_key(post: Post) -> object:
    """Posts of one event share a key; one without an event is its own."""
    return post.batch_id if post.batch_id is not None else ("row", post.row_ids)


def _albums(group: list[Post]) -> list[list[Post]]:
    """One event's posts in chunks of at most ALBUM_MAX; a chunk under
    ALBUM_MIN is not an album, so its posts go out one by one."""
    chunks = [group[i : i + ALBUM_MAX] for i in range(0, len(group), ALBUM_MAX)]
    return [
        piece
        for chunk in chunks
        for piece in ([chunk] if len(chunk) >= ALBUM_MIN else [[post] for post in chunk])
    ]


def _batches(posts: list[Post]) -> list[list[Post]]:
    """Consecutive posts from the same event, as one album when there are
    ALBUM_MIN or more of them; everything else one by one, in id order."""
    return [piece for _, group in groupby(posts, _event_key) for piece in _albums(list(group))]


# Cards drawn from the card alone (the banner also gets its background).
_PLAIN_CARDS: dict[type, Callable[[Any, bytes | None], bytes]] = {
    SeasonBanner: render_season_banner,
    GoalCard: lambda card, _background: render_goal_card(card),
}


def _draw(post: Post, faces: list[bytes | None]) -> bytes:
    """Render the post's card on a worker thread: background lookup included."""
    slot = post.background_slot
    seed = post.avatar_ids[0] if post.avatar_ids else 0
    background = post.background
    if background is None and slot:
        background = load_background(slot, seed)
    card = post.card
    if isinstance(card, UnlockCard):
        return render_unlock_card(card, faces[0] if faces else None, background)
    plain = _PLAIN_CARDS.get(type(card))
    if plain is not None:
        return plain(card, background)
    if isinstance(card, PodiumCard):
        entries = tuple(replace(e, avatar=a) for e, a in zip(card.entries, faces, strict=False))
        return render_podium_card(replace(card, entries=entries), background)
    raise ValueError("post has no card")


AvatarCache = dict[int, bytes | None]


async def _faces(
    context: ContextTypes.DEFAULT_TYPE, post: Post, cache: AvatarCache
) -> list[bytes | None]:
    """The post's avatars; each player is fetched once per drain, not once per card."""
    for user_id in post.avatar_ids:
        if user_id not in cache:
            cache[user_id] = await fetch_avatar(
                context.bot, user_id, context.bot_data["session_factory"]
            )
    return [cache[user_id] for user_id in post.avatar_ids]


async def _image(
    context: ContextTypes.DEFAULT_TYPE, post: Post, cache: AvatarCache
) -> bytes | None:
    if post.card is None:
        return post.photo
    faces = await _faces(context, post, cache)
    try:
        return await asyncio.to_thread(_draw, post, faces)
    except (OSError, ValueError) as exc:
        logger.error(
            "couldn't draw the card for {outbox_ids}: {error} — posting text",
            outbox_ids=post.row_ids,
            error=exc,
        )
        return None


def _row_ids(group: list[Post]) -> list[int]:
    return [i for post in group for i in post.row_ids]


async def _send_album(
    context: ContextTypes.DEFAULT_TYPE, group: list[Post], images: list[bytes]
) -> None:
    media = [
        InputMediaPhoto(image, caption=post.text) for image, post in zip(images, group, strict=True)
    ]
    await context.bot.send_media_group(media=media, **where(context, group[0]))


async def _send_each(
    context: ContextTypes.DEFAULT_TYPE, group: list[Post], images: list[bytes | None]
) -> tuple[list[int], list[int], set[int]]:
    """One message per post, reusing the bytes already rendered (a card that
    failed to draw goes out as text). A failure stops here: the posts before
    it stay posted, it and the rest are reported failed. The third value is the
    rows of DMs given up on: settled like posted, but not actually sent."""
    given_up: set[int] = set()
    for done, (post, image) in enumerate(zip(group, images, strict=True)):
        try:
            await send_one(context, post, image)
        except Forbidden as exc:
            if post.dm_to is None:
                logger.error(
                    "failed to post announcement {outbox_ids}: {error}",
                    outbox_ids=post.row_ids,
                    error=exc,
                )
                return _row_ids(group[:done]), _row_ids(group[done:]), given_up
            logger.warning(
                "couldn't DM {recipient} their season pass notice: {error} — given up",
                recipient=post.dm_to,
                recipient_id=post.dm_to,
                error=exc,
            )
            given_up.update(post.row_ids)
        except TelegramError as exc:
            logger.error(
                "failed to post announcement {outbox_ids}: {error}",
                outbox_ids=post.row_ids,
                error=exc,
            )
            return _row_ids(group[:done]), _row_ids(group[done:]), given_up
    return _row_ids(group), [], given_up


async def _send(
    context: ContextTypes.DEFAULT_TYPE, group: list[Post], cache: AvatarCache
) -> tuple[list[int], list[int]]:
    """Post a group; returns (posted row ids, failed row ids). A group of
    ALBUM_MIN or more goes out as one album if every card drew, otherwise
    post by post from the images already rendered; nothing is drawn twice."""
    ids = _row_ids(group)
    if all(not post.text for post in group):
        logger.warning("announcement {outbox_ids} had nothing left to say", outbox_ids=ids)
        return ids, []
    images = [await _image(context, post, cache) for post in group]
    rendered = [image for image in images if image is not None]
    if len(group) > 1 and len(rendered) == len(group):
        try:
            await _send_album(context, group, rendered)
        except TelegramError as exc:
            logger.error(
                "failed to post announcement {outbox_ids}: {error}", outbox_ids=ids, error=exc
            )
            return [], ids
        posted, failed, given_up = ids, [], set()
    else:
        posted, failed, given_up = await _send_each(context, group, images)
    sent = [row_id for row_id in posted if row_id not in given_up]
    if sent:
        logger.info("posted announcement {outbox_ids}", outbox_ids=sent)
    return posted, failed


# One drain at a time: the repeating job and the boss start (drain()) must
# never both send the same pending row.
_DRAIN_LOCK = asyncio.Lock()


@job_log_scope()
async def drain_outbox(context: ContextTypes.DEFAULT_TYPE) -> None:
    """The repeating OUTBOX_POLL_SECONDS job."""
    await drain(context)


async def drain(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Posts what is pending now, in id order. The repeating job calls it,
    and so does the boss start (jobs/timers/bot_claim.py), so "goal
    reached" and "the Gashadokuro rises" land before the boss's stage 1.
    No log scope of its own: a caller's context stays as it is."""
    async with _DRAIN_LOCK:
        await _drain_pending(context)


async def _drain_pending(context: ContextTypes.DEFAULT_TYPE) -> None:
    session_factory = context.bot_data["session_factory"]
    cache: AvatarCache = {}
    for group in _batches(_collect(session_factory)):
        posted, failed = await _send(context, group, cache)
        with session_scope(session_factory) as session:
            if posted:
                outbox.mark_posted(session, posted)
            if failed:
                outbox.mark_failed(session, failed)
        if failed:
            # Stop here: the rest stay pending, untouched and in order, so a
            # short outage neither burns their attempts nor reorders them.
            return
