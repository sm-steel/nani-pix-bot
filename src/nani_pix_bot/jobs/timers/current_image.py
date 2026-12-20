"""Posting/pinning the group topic's "current image" (a pixelation
stage or a final reveal), and the shared "only clean up once the
announcement is confirmed sent" tail end every terminal (WON/UNSOLVED)
outcome needs — see MECHANICS.md's "Pixelation stages" and "Cleanup"
notes."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace

from loguru import logger
from sqlalchemy.orm import Session, sessionmaker
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)
from telegram.error import TelegramError, TimedOut
from telegram.ext import ContextTypes

from nani_pix_bot.db import session_scope
from nani_pix_bot.jobs import reveal
from nani_pix_bot.jobs.reveal import RevealWinner
from nani_pix_bot.jobs.timers import companion_stage
from nani_pix_bot.models.enums import GameStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n, mascot, settings
from nani_pix_bot.services.clues import author_list, handouts
from nani_pix_bot.services.cosmetics import costume as costumes
from nani_pix_bot.services.economy import bounty
from nani_pix_bot.services.game import reveal_extras
from nani_pix_bot.services.mascot import Pose
from nani_pix_bot.services.ny27_social import art as companion_art
from nani_pix_bot.services.ny27_social import display as companion_display
from nani_pix_bot.services.reveal import pipeline
from nani_pix_bot.services.reveal import store as reveal_store


async def post_current_image(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    *,
    photo,
    caption: str,
) -> Message | None:
    """Sends `photo` to the game topic, then best-effort swaps the
    pinned "current image" for just this one message — see
    services/settings/bot_settings.py's get/set_pinned_message_id.
    Pin/unpin calls are wrapped and logged at WARNING on failure rather
    than raising: the bot may simply lack the "Pin messages" admin
    permission in the group, which shouldn't block the image itself
    from being posted. Takes chat_id/message_thread_id from
    `context.bot_data` rather than as parameters — every call site
    posts to the same group/topic, so there's never a different
    destination to pass in.

    Takes a `session_factory` rather than a live `session` deliberately:
    this function used to run inside whatever transaction the caller had
    open, so a Telegram timeout here (a real, recurring failure — see
    ARCHITECTURE.md's proxy-hop note) would roll back state the caller had
    already decided on, even though the message may have actually reached
    the group (a timeout means "no ack in time," not "didn't send"). It now
    owns its own short transaction for the pin bookkeeping, entirely
    decoupled from any caller's — callers are responsible for committing
    their own state before calling this. Returns `None` (rather than
    raising) if `send_photo` itself fails, so a flaky send never undoes
    work a caller already committed; callers that need to react to a
    failed announcement (e.g. gating cleanup on a confirmed send) check
    for `None`."""
    return await _post_photo(context, session_factory, photo, caption, None)


async def _post_photo(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    photo,
    caption: str,
    reply_markup: InlineKeyboardMarkup | None,
) -> Message | None:
    """The shared send-then-pin tail of post_current_image/post_stage_image
    — see post_current_image's docstring for the contract."""
    chat_id = context.bot_data["group_chat_id"]
    message_thread_id = context.bot_data["game_topic_id"]
    try:
        message = await context.bot.send_photo(
            chat_id=chat_id,
            message_thread_id=message_thread_id,
            photo=photo,
            caption=caption,
            reply_markup=reply_markup,
        )
    except TelegramError as exc:
        logger.warning(
            "failed to post the current image to chat {group_chat_id}: {error}",
            group_chat_id=chat_id,
            error=exc,
        )
        return None

    pinned = await _pin(context, session_factory, message.message_id)
    logger.info(
        "image posted to the group{pinned} (msg {msg_id})",
        pinned=" and pinned" if pinned else "",
        msg_id=message.message_id,
    )
    return message


async def _pin(
    context: ContextTypes.DEFAULT_TYPE, session_factory: sessionmaker[Session], message_id: int
) -> bool:
    """Best-effort swap of the pinned "current image" for `message_id` —
    pin/unpin failures are logged and swallowed, never raised. Returns
    whether the pin itself succeeded, for the caller's log line."""
    chat_id = context.bot_data["group_chat_id"]
    with session_scope(session_factory) as session:
        previous_pinned_id = settings.get_pinned_message_id(session)
        if previous_pinned_id is not None:
            try:
                await context.bot.unpin_chat_message(chat_id=chat_id, message_id=previous_pinned_id)
            except TelegramError as exc:
                logger.warning(
                    "failed to unpin msg {msg_id} in chat {group_chat_id}: {error}",
                    msg_id=previous_pinned_id,
                    group_chat_id=chat_id,
                    error=exc,
                )

        try:
            await context.bot.pin_chat_message(
                chat_id=chat_id, message_id=message_id, disable_notification=True
            )
            settings.set_pinned_message_id(session, message_id)
        except TelegramError as exc:
            logger.warning(
                "failed to pin msg {msg_id} in chat {group_chat_id}: {error}",
                msg_id=message_id,
                group_chat_id=chat_id,
                error=exc,
            )
            return False
    return True


def shop_link_url(context: ContextTypes.DEFAULT_TYPE) -> str | None:
    """The DM deep link that opens the clue shop, or None while the bot's
    own username is unknown (bot_data["bot_username"] is written by
    app.py's _post_init, so it is absent until the first getMe answers
    and in tests)."""
    username = context.bot_data.get("bot_username")
    if not username:
        return None
    return f"https://t.me/{username}?start=shop"


def _pot_line(session: Session, lang: str) -> str:
    """The "\n💰 Bounty: N 💠" caption line for the running game's pot, or
    "" when there is no active game or its pot is empty."""
    game = game_service.active_or_setup_game(session)
    if game is None or game.status != GameStatus.ACTIVE:
        return ""
    pot = bounty.pot_balance(session, game.id)
    if pot <= 0:
        return ""
    return "\n" + i18n.t("bounty.caption_line", lang, amount=pot)


async def post_stage_image(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    *,
    photo,
    caption: str,
) -> Message | None:
    """post_current_image for a pixelation *stage* post (never a reveal):
    the same send/pin contract, plus a single URL button that deep-links
    to the DM clue shop. The button is omitted while the bot's username
    is unknown."""
    url = shop_link_url(context)
    markup = None
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        caption += _pot_line(session, lang)
    if url is not None:
        button = InlineKeyboardButton(i18n.t("shop.button", lang), url=url)
        markup = InlineKeyboardMarkup([[button]])
    message = await _post_photo(context, session_factory, photo, caption, markup)
    companion_stage.remember(context, message)
    return message


def _photo_album(photos: tuple[bytes, bytes], caption: str) -> list[InputMediaPhoto]:
    """The 2-photo album, the caption on the first."""
    return [InputMediaPhoto(media=photos[0], caption=caption), InputMediaPhoto(media=photos[1])]


async def _post_album(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    media: list[InputMediaPhoto],
) -> tuple[Message, ...] | None:
    """The send-then-pin tail of post_stage_images: sends the album, then
    best-effort swaps the pinned "current image" for its first message (a
    pin holds one message, so the pinned preview shows only the first photo).
    Returns None, never raising, on a failed or empty send."""
    chat_id = context.bot_data["group_chat_id"]
    message_thread_id = context.bot_data["game_topic_id"]
    try:
        result = await context.bot.send_media_group(
            chat_id=chat_id,
            message_thread_id=message_thread_id,
            media=media,
        )
    except TelegramError as exc:
        logger.warning(
            "failed to post the current images to chat {group_chat_id}: {error}",
            group_chat_id=chat_id,
            error=exc,
        )
        return None

    if not result:
        logger.warning(
            "send_media_group returned an empty result for chat {group_chat_id}",
            group_chat_id=chat_id,
        )
        return None

    pinned = await _pin(context, session_factory, result[0].message_id)
    logger.info(
        "image pair posted to the group{pinned} (msgs {msg_ids})",
        pinned=" and pinned" if pinned else "",
        msg_ids=", ".join(str(message.message_id) for message in result),
    )
    return tuple(result)


async def post_stage_images(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    *,
    photos: tuple[bytes, bytes],
    caption: str,
) -> tuple[Message, ...] | None:
    """Sends the 2-photo HARD MODE *stage* post (never a reveal) as an album,
    with the same session-factory/pin contract as post_current_image:
    a media group can't carry buttons, so the DM clue-shop link goes in
    the caption instead (omitted while the bot's username is unknown)."""
    with session_scope(session_factory) as session:
        caption += _pot_line(session, settings.get_language(session))
    url = shop_link_url(context)
    if url is not None:
        caption = f"{caption}\n🛒 {url}"
    return await _post_album(context, session_factory, _photo_album(photos, caption))


@dataclass(frozen=True)
class RevealTarget:
    """Which game's pre-rendered reveal to post, and who (if anyone) won it.
    `leading_extras` go first in message 2 of the ending (HARD MODE's other
    screenshot). `clear_clues` False keeps the game's clue screenshot bytes after a
    timed-out video (the HARD MODE vote opening: they go when it closes). `clues` are the
    clue screenshots the caller already holds (/stop deletes the game, and
    its handouts with it, before the reveal); None reads them from the DB.
    `vote_open`: posted as a HARD MODE winner vote opens, before anyone knows
    whether it will crown a winner. `costume`: Nani's costume, for a game whose
    row is already gone (/stop); None reads it from the game."""

    game_id: int
    winner: RevealWinner | None
    clear_clues: bool = True
    leading_extras: tuple[bytes, ...] = ()
    clues: tuple[bytes, ...] | None = None
    vote_open: bool = False
    costume: str | None = None
    companion: companion_art.CompanionArt | None = None

    @property
    def pose(self) -> Pose:
        """Nani Pix's pose on this reveal's ending and photos (issue #461)."""
        return mascot.ending_pose(won=self.winner is not None, vote_open=self.vote_open)


async def _render(
    context: ContextTypes.DEFAULT_TYPE, target: RevealTarget, clear: bytes
) -> bytes | None:
    return await reveal.render_reveal(
        context.application,
        target.game_id,
        clear,
        target.winner,
        nani=pipeline.Nani(target.pose, target.costume, target.companion),
    )


def _dressed(session_factory: sessionmaker[Session], target: RevealTarget) -> RevealTarget:
    """`target` with Nani's costume filled in: its own, else the game's, read live (a
    deleted game's is None). A failed lookup is logged and leaves her plain: it never
    blocks the reveal. The render and photo lines log the costume she ends up in."""
    try:
        with session_scope(session_factory) as session:
            costume = target.costume or costumes.for_game_id(session, target.game_id)
            game = session.get(Game, target.game_id)
            pet = _reveal_companion(session, game, target)
    except Exception as exc:
        logger.opt(exception=exc).error(
            "couldn't read Nani's costume; the reveal shows her plain", game_id=target.game_id
        )
        return target
    return replace(target, costume=costume, companion=pet)


def _reveal_companion(
    session: Session, game: Game | None, target: RevealTarget
) -> companion_art.CompanionArt | None:
    if game is None or target.vote_open:
        return None
    winner = target.winner.user_id if target.winner is not None else None
    return companion_display.ending(session, game, winner)


async def _send_video(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    video: bytes,
    caption: str,
) -> Message | None:
    """Sends the reveal video then pins it; None (logged) when Telegram
    rejects it. A `TimedOut` propagates: the video may have been delivered."""
    try:
        message = await context.bot.send_video(
            chat_id=context.bot_data["group_chat_id"],
            message_thread_id=context.bot_data["game_topic_id"],
            video=video,
            caption=caption,
            supports_streaming=True,
        )
    except TimedOut as exc:
        logger.warning(
            "reveal video send timed out; not falling back, it may have been delivered: {error}",
            error=exc,
        )
        raise
    except TelegramError as exc:
        logger.warning("Telegram rejected the reveal video: {error}", error=exc)
        return None
    pinned = await _pin(context, session_factory, message.message_id)
    logger.info(
        "reveal video posted to the group{pinned} (msg {msg_id}, {kib} KiB)",
        pinned=" and pinned" if pinned else "",
        msg_id=message.message_id,
        kib=len(video) // 1024,
    )
    return message


def free_reveal_slot(context: ContextTypes.DEFAULT_TYPE, game_id: int) -> None:
    """reveal.finished after a confirmed send; a failure here is logged,
    never allowed to mask the send that succeeded."""
    try:
        reveal.finished(context.application, game_id)
    except Exception as exc:
        logger.opt(exception=exc).error("couldn't free the reveal slot", game_id=game_id)


async def post_reveal(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    target: RevealTarget,
    photo: bytes,
    caption: str,
) -> Message | None:
    """post_current_image for the end of a game, in two messages.

    Message 1 is the animated reveal video (caption and pin as for the
    photo), falling back to exactly the photo post when there is no video
    or Telegram rejects it (but not on a timeout: the video may have
    arrived, so None is returned). The reveal slot is freed once something
    was confirmed sent; None, keeping the slot, when nothing was.

    Message 2 is an unpinned album of `target.leading_extras` plus every clue
    screenshot handed out in the game (originals, refunded ones included).
    It goes out unless message 1 failed outright. After a timed-out video
    the clue bytes are cleared here, once the album is confirmed sent
    (the caller sees None and so never clears them); `target.clear_clues`
    False keeps them (the HARD MODE vote opening). `photo` is the game's stored
    image bytes (what the pre-render used)."""
    target = _dressed(session_factory, target)
    video = await _render(context, target, photo)
    sent = None
    timed_out = False
    if video is not None:
        try:
            sent = await _send_video(context, session_factory, video, caption)
        except TimedOut:
            timed_out = True
    if sent is None and not timed_out:
        # Nani on a copy: `photo` itself stays the stored bytes the pre-render was made from.
        logger.info(
            "posting the reveal photo, Nani {pose}, costume={costume}",
            pose=target.pose.value,
            costume=target.costume,
            game_id=target.game_id,
        )
        with_nani = await asyncio.to_thread(mascot.add_to_jpeg, photo, target.pose, target.costume)
        with_nani = await asyncio.to_thread(companion_art.reveal_still, with_nani, target.companion)
        sent = await post_current_image(context, session_factory, photo=with_nani, caption=caption)
    if sent is not None:
        free_reveal_slot(context, target.game_id)
    elif not timed_out:
        logger.info("reveal not sent — skipping the clue album", game_id=target.game_id)
        return None
    try:
        await _post_clue_album(context, session_factory, target, timed_out)
    except Exception as exc:
        # Message 1 may already be out: nothing here may block the caller's cleanup.
        logger.opt(exception=exc).error(
            "couldn't post the clue album after the reveal", game_id=target.game_id
        )
    return sent


async def _post_clue_album(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    target: RevealTarget,
    timed_out: bool,
) -> None:
    """Message 2 of post_reveal; after a timed-out video, also drops the
    clue bytes once the album is confirmed sent."""
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        clues = (
            target.clues
            if target.clues is not None
            else handouts.revealed_images(session, target.game_id)
        )
    images = await asyncio.to_thread(
        _with_nani, [*target.leading_extras, *clues], target.pose, target.costume
    )
    extras_sent = await _post_extras(context, images, lang)
    if timed_out and extras_sent and target.clear_clues:
        with session_scope(session_factory) as session:
            cleared = handouts.clear_images(session, target.game_id)
            author_list.clear_images(session, target.game_id)
        logger.info("cleared {count} clue image(s) after the reveal", count=cleared)


def _with_nani(images: list[bytes], pose: Pose, costume: str | None) -> list[bytes]:
    """The clue album's photos with Nani in the reveal's pose and costume; CPU-bound, run
    in a thread."""
    return [mascot.add_to_jpeg(image, pose, costume) for image in images]


async def _post_extras(
    context: ContextTypes.DEFAULT_TYPE, images: Sequence[bytes], lang: str
) -> bool:
    """Message 2 of an ending: `images` as unpinned photo albums of at most
    ALBUM_LIMIT, the clues caption on the very first photo. A lone photo is
    a plain photo (an album needs two). True when every batch was sent;
    never raises, so a failure here cannot block the reveal or its cleanup."""
    if not images:
        return True
    chat_id = context.bot_data["group_chat_id"]
    thread_id = context.bot_data["game_topic_id"]
    caption: str | None = i18n.t("reveal.clues_caption", lang)
    try:
        for batch in reveal_extras.batches(images):
            if len(batch) == 1:
                await context.bot.send_photo(
                    chat_id=chat_id, message_thread_id=thread_id, photo=batch[0], caption=caption
                )
            else:
                media = [
                    InputMediaPhoto(media=image, caption=caption if index == 0 else None)
                    for index, image in enumerate(batch)
                ]
                await context.bot.send_media_group(
                    chat_id=chat_id, message_thread_id=thread_id, media=media
                )
            caption = None
    except TelegramError as exc:
        logger.error(
            "failed to post the clue album to chat {group_chat_id}: {error}",
            group_chat_id=chat_id,
            error=exc,
        )
        return False
    logger.info("clue album posted to the group ({count} image(s))", count=len(images))
    return True


async def post_reveal_pair(
    context: ContextTypes.DEFAULT_TYPE,
    session_factory: sessionmaker[Session],
    target: RevealTarget,
    photos: tuple[bytes, bytes],
    caption: str,
) -> Message | None:
    """post_reveal for hard mode: the video (or photo) of the screenshot the
    slot chose is message 1; the other screenshot leads message 2, ahead of
    the clue screenshots."""
    with session_scope(session_factory) as session:
        slot = reveal_store.load(session)
        choice = slot.image_choice if slot is not None and slot.game_id == target.game_id else None
    first, second = (photos[1], photos[0]) if choice == "b" else photos
    return await post_reveal(
        context,
        session_factory,
        replace(target, leading_extras=(second, *target.leading_extras)),
        first,
        caption,
    )


def clear_image_if_sent(
    session_factory: sessionmaker[Session], game_id: int, sent: Message | None
) -> None:
    """Shared tail end of a terminal (WON/UNSOLVED) reveal: only drop the
    stored screenshot bytes once the reveal is confirmed sent (see
    MECHANICS.md's "Cleanup" note) — re-fetches the row in its own
    session since the caller's committing session has already closed by
    the time `sent` is known. A no-op if `sent` is None (the announcement
    failed) or the row is somehow already gone.

    `sent` is the reveal's message 1 (post_reveal / post_reveal_pair),
    only ever checked for `is None`. Confirmed sent, it also drops the
    game's kept clue screenshots and the author's list's originals (the
    album went out with the reveal)."""
    if sent is None:
        logger.info("reveal not confirmed sent — keeping the screenshot bytes", game_id=game_id)
        return
    with session_scope(session_factory) as session:
        handouts.clear_images(session, game_id)
        author_list.clear_images(session, game_id)
        game = session.get(Game, game_id)
        if game is None:
            logger.debug("row already gone — no screenshot bytes to clear", game_id=game_id)
            return
        if game.hard_mode:
            game_service.clear_hard_mode_images(game)
        else:
            game_service.clear_original_screenshot(game)
        logger.info("screenshot bytes cleared after the reveal", game_id=game_id)
