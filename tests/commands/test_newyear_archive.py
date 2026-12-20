from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from PIL import Image
from telegram import Message
from telegram.constants import ChatMemberStatus, ChatType

from nani_pix_bot.commands import onboarding, season_navigation
from nani_pix_bot.commands.newyear_archive_views import (
    Page,
    album_view,
    parse_page,
    replay_view,
)
from nani_pix_bot.commands.season_entries import load
from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import ItemSource, SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import i18n
from nani_pix_bot.services.seasons.ending_album import ALBUM
from nani_pix_bot.services.seasons.marathon import Progress


@pytest.mark.parametrize("owned", [0, 1, 35, 36])
@pytest.mark.parametrize("lang", ["en", "ru"])
def test_gallery_overall_meter_and_six_sets(owned, lang):
    page = Page("album", 52, 4)
    view = album_view(page, frozenset(range(1, owned + 1)), 4, lang)
    assert view is not None
    assert f"{owned}/36" in view.text
    assert len(view.rows) == 8
    for row in view.rows:
        for button in row:
            assert isinstance(button.callback_data, str)
            assert len(button.callback_data.encode()) <= 64


def test_tampered_card_button_cannot_read_hidden_media(tmp_path):
    path = tmp_path / "album"
    path.mkdir()
    Image.new("RGB", (16, 9), "red").save(path / "01.webp")
    page = Page("card", 52, 4, 1)
    assert album_view(page, frozenset(), 4, "en", assets=tmp_path) is None
    view = album_view(page, frozenset({1}), 4, "en", assets=tmp_path)
    assert view is not None
    assert view.photo


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_visitor_can_browse_without_room_display_and_missing_media_has_caption(tmp_path, lang):
    page = Page("card", 52, 4, 1)
    view = album_view(page, frozenset({1}), 7, lang, assets=tmp_path)
    assert view is not None
    assert view.photo is None
    assert i18n.t("album.card.1", lang) in view.text
    assert i18n.t("newyear.media_unavailable", lang) in view.text
    assert not any(
        str(button.callback_data).startswith("ny:d:") for row in view.rows for button in row
    )


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_visitor_can_follow_each_set_and_character_in_both_languages(tmp_path, lang, records):
    cards = frozenset(range(1, 37))
    root = album_view(Page("album", 52, 4), cards, 7, lang, assets=tmp_path)
    assert root is not None
    for (button,), group in zip(root.rows[: len(ALBUM)], ALBUM, strict=True):
        assert i18n.t(f"album.set.{group.key}", lang) in button.text
        page = parse_page(str(button.callback_data))
        assert page is not None
        view = album_view(page, cards, 7, lang, assets=tmp_path)
        assert view is not None
        for card_button in (*view.rows[0], *view.rows[1]):
            card_page = parse_page(str(card_button.callback_data))
            assert card_page is not None
            card = album_view(card_page, cards, 7, lang, assets=tmp_path)
            assert card is not None
            for character_button in card.rows[0]:
                character_page = parse_page(str(character_button.callback_data))
                assert character_page is not None
                character = album_view(character_page, cards, 7, lang, assets=tmp_path)
                assert character is not None
                assert character.text.startswith(f"{character_button.text}\n")
    assert not any("missing i18n key" in message for _, message in records)


@pytest.mark.parametrize(
    "raw", ["ny:c:52:4:37", "ny:s:52:4:0", "ny:e:52:4:10", "ny:c:52:4:-1", "ny:c:0:4:1"]
)
def test_stale_buttons_are_rejected(raw):
    assert parse_page(raw) is None


def test_replay_reads_archived_unlocks_without_granting(tmp_path):
    page = Page("episode", 52, 4, 6)
    progress = Progress(9, frozenset({1, 6}))
    view = replay_view(page, progress, "ru", assets=Path(tmp_path))
    assert view is not None
    assert "Ещё одну серию" in view.text
    assert view.photo is None
    assert progress.chapters == frozenset({1, 6})
    assert replay_view(Page("episode", 52, 4, 7), progress, "ru") is None


@pytest.mark.parametrize("entry", ["command", "group_link", "legacy_link"])
async def test_album_username_opens_the_requested_players_archive(session_factory, entry):
    from_group = entry == "group_link"
    now = datetime.now(UTC)
    with session_factory.begin() as session:
        season = SeasonSchedule(
            id=9,
            run_id="newyear_1",
            created_by=4,
            status=SeasonStatus.ENDED,
            start_at=now - timedelta(days=12),
            started_at=now - timedelta(days=12),
            end_at=now - timedelta(days=1),
            ended_at=now - timedelta(days=1),
        )
        session.add_all(
            [season, Player(telegram_user_id=4), Player(telegram_user_id=8, username="Bob")]
        )
        session.flush()
        session.add(
            OwnedItem(
                player_id=8, item_id="newyear_1/album_card.01", source=ItemSource.ALBUM, season_id=9
            )
        )

    message = MagicMock(spec=Message)
    message.message_thread_id = 7
    message.chat.type = ChatType.SUPERGROUP if from_group else ChatType.PRIVATE
    message.chat.id = -42 if from_group else 4
    update = Mock(
        message=message,
        effective_message=message,
        effective_chat=message.chat,
        effective_user=Mock(id=4),
        callback_query=None,
    )
    context = MagicMock(args=["@bob"])
    context.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": -42,
        "game_topic_id": 7,
        "bot_username": "nani",
        "season_entries": load(),
    }
    context.bot.get_chat_member = AsyncMock(return_value=Mock(status=ChatMemberStatus.MEMBER))
    if entry == "legacy_link":
        context.args = ["ny_album_Bob"]
        await onboarding.start_command(update, context)
    else:
        await season_navigation._command("album", update, context)

    if from_group:
        ((button,),) = message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
        assert button.url == "https://t.me/nani?start=ny27_album_8"
        message.chat.type = ChatType.PRIVATE
        message.chat.id = 4
        context.args = ["ny27_album_8"]
        await onboarding.start_command(update, context)

    reply = message.reply_text.await_args
    assert "1/36" in reply.args[0]
    routes = [
        button.callback_data
        for row in reply.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert "ny:s:9:8:1" in routes
    assert "ny:s:9:4:1" not in routes
    assert all(len(route.encode()) <= 64 for route in routes)
