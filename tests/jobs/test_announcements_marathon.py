from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.error import TelegramError

from nani_pix_bot.db import session_scope
from nani_pix_bot.jobs import announcements, story_posts
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.services import settings
from nani_pix_bot.services.seasons import story_content


def _queue(session_factory):
    with session_scope(session_factory) as session:
        for chapters, recap in [([1], False), ([2, 3, 4, 5, 6], True), ([7], False)]:
            session.add(
                AnnouncementOutbox(
                    kind="marathon_story",
                    payload={"season_id": 15, "chapters": chapters, "recap": recap},
                )
            )


def _context(session_factory):
    context = MagicMock()
    context.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": 55,
        "game_topic_id": 7,
        "bot_username": "test_nani_bot",
    }
    context.bot.send_message = AsyncMock()
    context.bot.send_photo = AsyncMock()
    return context


@pytest.mark.parametrize("lang", ["en", "ru"])
async def test_marathon_posts_wait_retry_and_replay_in_order(
    session_factory, quiet_now, tmp_path, monkeypatch, lang
):
    opening = story_content.scene(1, lang).title
    monkeypatch.setattr(story_posts, "ASSETS", tmp_path)
    _queue(session_factory)
    with session_scope(session_factory) as session:
        settings.set_language(session, lang)
        settings.set_quiet_hours(session, quiet_now)
    context = _context(session_factory)
    await announcements.drain(context)
    context.bot.send_message.assert_not_awaited()

    with session_scope(session_factory) as session:
        settings.clear_quiet_hours(session)
    context.bot.send_message.side_effect = TelegramError("temporary failure")
    await announcements.drain(context)
    context.bot.send_message.assert_awaited_once()
    assert opening in context.bot.send_message.await_args.kwargs["text"]

    context.bot.send_message.side_effect = None
    await announcements.drain(context)
    await announcements.drain(context)
    posts = context.bot.send_message.await_args_list
    assert len(posts) == 4
    assert opening in posts[1].kwargs["text"]
    recap = posts[2].kwargs["reply_markup"].inline_keyboard
    assert [row[0].url.rsplit("_", 1)[-1] for row in recap] == list("23456")
    assert posts[3].kwargs["reply_markup"].inline_keyboard[0][0].url.endswith("_7")
    context.bot.send_photo.assert_not_awaited()
