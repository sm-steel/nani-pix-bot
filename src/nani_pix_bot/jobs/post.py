"""One announcement as it will be sent: text, optional card, where it goes,
and how one goes out (the card or text, then its rich message if it has one)."""

from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from typing import TypedDict

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import dm_link
from nani_pix_bot.commands.helpers.rich import RichTarget, send_rich
from nani_pix_bot.services.cards import GoalCard, PodiumCard, SeasonBanner, UnlockCard


@dataclass(frozen=True)
class Post:
    row_ids: tuple[int, ...]
    text: str
    card: UnlockCard | PodiumCard | SeasonBanner | GoalCard | None = None
    avatar_ids: tuple[int, ...] = ()
    batch_id: int | None = None
    background_slot: str | None = None
    background: bytes | None = None
    dm_to: int | None = None  # a player's DM instead of the topic
    # Rich-message markdown sent right after (the season guide). Only a post
    # with a batch_id joins an album, so a post with `rich` is always sent alone.
    rich: str | None = None
    photo: bytes | None = None
    deep_links: tuple[tuple[str, str], ...] = ()
    dm_payload: str | None = None
    expires_at: datetime | None = None  # exclusive UTC delivery deadline


class Where(TypedDict, total=False):
    chat_id: int
    message_thread_id: int


class _Delivery(Where, total=False):
    reply_markup: InlineKeyboardMarkup


def where(context: ContextTypes.DEFAULT_TYPE, post: Post) -> Where:
    if post.dm_to is not None:
        return {"chat_id": post.dm_to}
    return {
        "chat_id": context.bot_data["group_chat_id"],
        "message_thread_id": context.bot_data["game_topic_id"],
    }


async def send_one(context: ContextTypes.DEFAULT_TYPE, post: Post, image: bytes | None) -> None:
    """A photo with the caption, or the text alone when there's no card,
    then the post's rich message (the season guide), if it has one."""
    if not post.text:
        return
    link = dm_link(context, post.dm_payload) if post.dm_payload else None
    text = f"{post.text}\n\n{link}" if link else post.text
    options: _Delivery = {**where(context, post)}
    links = [
        [InlineKeyboardButton(label, url=url)]
        for label, payload in post.deep_links
        if (url := dm_link(context, payload)) is not None
    ]
    if links:
        options["reply_markup"] = InlineKeyboardMarkup(links)
    if image is None:
        await context.bot.send_message(text=text, **options)
    else:
        await context.bot.send_photo(photo=image, caption=text, **options)
    if post.rich is not None:
        target = where(context, post)
        rich_target = RichTarget(target["chat_id"], target.get("message_thread_id"))
        await send_rich(context.bot, rich_target, post.rich)
        logger.info("posted the rich message of announcement {outbox_ids}", outbox_ids=post.row_ids)


ALBUM_MIN = 3
ALBUM_MAX = 10  # Telegram's album size limit


def _event_key(post: Post) -> object:
    """Keep expiring posts separate so each gets a delivery-time check."""
    if post.batch_id is not None and post.expires_at is None:
        return post.batch_id
    return ("row", post.row_ids)


def _albums(group: list[Post]) -> list[list[Post]]:
    """One event's posts in chunks of at most ALBUM_MAX; a chunk under
    ALBUM_MIN is not an album, so its posts go out one by one."""
    chunks = [group[i : i + ALBUM_MAX] for i in range(0, len(group), ALBUM_MAX)]
    return [
        piece
        for chunk in chunks
        for piece in ([chunk] if len(chunk) >= ALBUM_MIN else [[post] for post in chunk])
    ]


def batches(posts: list[Post]) -> list[list[Post]]:
    """Consecutive posts from the same event, as one album when there are
    ALBUM_MIN or more of them; everything else one by one, in id order."""
    return [piece for _, group in groupby(posts, _event_key) for piece in _albums(list(group))]


def row_ids(group: list[Post]) -> list[int]:
    return [i for post in group for i in post.row_ids]


async def send_album(
    context: ContextTypes.DEFAULT_TYPE, group: list[Post], images: list[bytes]
) -> None:
    media = [
        InputMediaPhoto(image, caption=post.text) for image, post in zip(images, group, strict=True)
    ]
    await context.bot.send_media_group(media=media, **where(context, group[0]))
