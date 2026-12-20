from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from alembic import command
from PIL import Image
from sqlalchemy import select
from telegram import Message
from telegram.constants import ChatMemberStatus, ChatType

from nani_pix_bot import app
from nani_pix_bot.commands import finale_archive, newyear_archive, season_navigation, trophies
from nani_pix_bot.db import make_session_factory
from nani_pix_bot.jobs import season_posts
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.enums import (
    CosmeticSlot,
    EventType,
    GameStatus,
    ItemSource,
    OutboxKind,
    PixelStage,
    SeasonStatus,
)
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonPass, SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonSnapshot
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.cards.backgrounds import season_stamp
from nani_pix_bot.services.cards.finale_assets import _art
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.events import to_event
from nani_pix_bot.services.ny27_cabinet import cabinet
from nani_pix_bot.services.ny27_social import companions, friendship
from nani_pix_bot.services.seasons import consumer, dispatch, finale, lifecycle, story_store
from tests.models.test_season_progress_mariadb import mariadb as mariadb
from tests.test_app import _config

START = datetime(2026, 12, 25, 21, tzinfo=UTC)
END = datetime(2027, 1, 10, 21, tzinfo=UTC)
_COSTUME = "newyear_1/mascot_costume.pajama_party"


def _play(session, season, when):
    game = Game(
        starter_id=7,
        season_id=season.id,
        status=GameStatus.ACTIVE,
        title_english="Anime",
        current_stage=PixelStage.STAGE_1,
    )
    session.add(game)
    if when > END:
        lifecycle.advance(session, END)
        assert season.status == SeasonStatus.CLOSING
        assert finale.snapshot_for_player(session, season.id, 7) is None
    game.status, game.winner_id, game.ended_at = GameStatus.WON, 8, when
    session.flush()
    session.add(GameGuess(game_id=game.id, player_id=8, text="Anime", stage=1, correct=True))
    row = EventLog(
        event_type=EventType.GAME_WON,
        game_id=game.id,
        actor_id=8,
        subject_id=7,
        occurred_at=when,
        data={"stage": 1, "hard_mode": False, "distinct_guessers": 1},
    )
    session.add(row)
    session.flush()
    event = to_event(row)
    assert dispatch.on_event(session, event) is dispatch.DispatchResult.TRANSACTIONAL
    consumer.on_event(session, event, transactional=True)


def _finish_run(session_factory):
    with session_factory() as session:
        season = SeasonSchedule(
            id=1,
            run_id=finale.RUN_ID,
            start_at=START,
            end_at=END,
            status=SeasonStatus.SCHEDULED,
            created_by=7,
        )
        session.add_all(
            [
                season,
                Player(telegram_user_id=7, first_name="Private host", username="archivehost"),
                Player(telegram_user_id=8, first_name="Private winner", username="archivewinner"),
            ]
        )
        session.add(BotSettings(id=settings.SETTINGS_ID, quiet_timezone="Europe/Moscow"))
        lifecycle.advance(session, START)
        _play(session, season, START + timedelta(hours=1))
        assert companions.equip(session, 7, "mochi")
        accessory = inventory.ItemGrant("newyear_1/pet_accessory.scarf", ItemSource.GIFT, season.id)
        inventory.grant(session, 7, accessory)
        assert companions.set_look(session, 7, "scarf", special=False)
        inventory.grant(session, 7, inventory.ItemGrant(_COSTUME, ItemSource.ADMIN, season.id))
        inventory.equip(session, 7, _COSTUME)
        session.get_one(SeasonPass, (1, 7)).premium_claimed = 10
        _play(session, season, END + timedelta(minutes=10))
        assert season.status == SeasonStatus.ENDED
        session.commit()


@pytest.fixture
async def finished_run(session_factory, monkeypatch):
    monkeypatch.setattr(dispatch, "_handlers", {})
    application = app.build_application(_config())
    _finish_run(session_factory)
    await application.bot_data["search_client"].aclose()
    restarted = app.build_application(_config())
    yield restarted
    await restarted.bot_data["search_client"].aclose()


def _request(finished_run, session_factory):
    update = MagicMock()
    chat = update.effective_chat
    chat.type = ChatType.PRIVATE
    update.effective_user.id = 7
    query = update.callback_query
    query.from_user.id = 7
    query.answer = AsyncMock()
    update.effective_message = message = query.message = MagicMock(spec=Message)
    message.reply_photo = AsyncMock()
    message.reply_text = AsyncMock()
    context = MagicMock()
    context.bot_data = {**finished_run.bot_data, "session_factory": session_factory}
    context.bot.get_chat_member = AsyncMock(return_value=MagicMock(status=ChatMemberStatus.MEMBER))
    return update, context, message


async def _replay_story_and_album(update, context, message, lang):
    for callback, label in (
        ("ny:e:1:7:1", i18n.t("marathon.chapter.1.title", lang)),
        ("ny:c:1:7:1", i18n.t("album.card.1", lang)),
    ):
        update.callback_query.data = callback
        await newyear_archive.archive_callback(update, context)
        reply = message.reply_photo.await_args.kwargs
        assert label in reply["caption"]
        assert Image.open(BytesIO(reply["photo"])).width > 0


@pytest.mark.parametrize("lang", ["en", "ru"])
async def test_private_archive_opens_all_five_real_destinations(
    finished_run, session_factory, lang
):
    with session_factory() as session:
        settings.set_language(session, lang)
        session.commit()
    update, context, message = _request(finished_run, session_factory)
    update.callback_query.data = "nyf:7:1:archive"
    await finale_archive.archive_callback(update, context)
    keyboard = message.reply_text.await_args.kwargs["reply_markup"]
    links = {button.callback_data for row in keyboard.inline_keyboard for button in row}
    for view, expected in {
        "marathon": i18n.t("marathon.progress", lang, count=2),
        "album": "/36",
        "friends": i18n.t("social.friends", lang),
        "trophies": i18n.t("trophies.title", lang),
    }.items():
        shared = view in {"friends", "trophies"}
        payload = f"ny27:7:{view}" if shared else f"nyf:7:1:{view}"
        assert payload in links
        update.callback_query.data = payload
        callback = season_navigation._callback if shared else finale_archive.archive_callback
        await callback(update, context)
        assert expected in message.reply_text.await_args.args[0]
    assert "nyf:7:1:clubroom" in links
    update.callback_query.data = "nyf:7:1:clubroom"
    await finale_archive.archive_callback(update, context)
    assert Image.open(BytesIO(message.reply_photo.await_args.args[0])).width > 0
    caption = message.reply_photo.await_args.kwargs["caption"]
    assert i18n.t("clubroom.archived", lang, stage="", count=2).strip() in caption
    await _replay_story_and_album(update, context, message, lang)
    update.effective_message = message
    message.chat_id = 7
    update.callback_query.data = "nyt:view:engraved_clapperboard"
    await trophies.trophies_callback(update, context)
    caption = message.reply_photo.await_args.kwargs["caption"]
    assert i18n.t("trophies.name.engraved_clapperboard", lang) in caption


@pytest.mark.parametrize("lang", ["en", "ru"])
async def test_postcard_replays_real_frozen_assets_and_group_recap_keeps_them_private(
    finished_run, session_factory, lang
):
    with session_factory() as session:
        settings.set_language(session, lang)
        data = finale.snapshot_for_player(session, 1, 7)
        assert data is not None
        assert (data["played"], data["hosted"], data["won"]) == (2, 2, 0)
        assert data["friend"] == finale.friendship_leader(friendship.scores(session, 7))
        assert story_store.owned_cards(session, 1, 7)
        assert any(data["keepsake"].endswith(trophy.key) for trophy in cabinet(session, 7))
        assert data["companion"]["item_id"] == "newyear_1/companion.mochi"
        assert data["companion"]["accessory"] == "scarf"
        assert data["equipped"]["mascot_costume"] == _COSTUME
        assert data["seal_plus"]
        art = _art(data)
        assert all((art.companion, art.costume, art.keepsake, art.seal))
        guest = finale.snapshot_for_player(session, 1, 8)
        assert guest is not None
        newcomer_art = _art(guest)
        assert newcomer_art.companion is None
        assert newcomer_art.costume is None
        assert newcomer_art.seal == season_stamp(finale.RUN_ID, plus=False)
        frozen_room = session.get_one(SeasonSnapshot, (1, "clubroom", "final")).data
        count = select(SeasonSnapshot.key).where(SeasonSnapshot.kind == "finale_postcard")
        assert set(session.scalars(count)) == {"7", "8"}
        end = session.scalar(
            select(AnnouncementOutbox).where(AnnouncementOutbox.kind == OutboxKind.SEASON_END)
        )
        assert end is not None
        public = season_posts.RENDERERS[OutboxKind.SEASON_END](session, end, lang)
        assert public is not None
        assert public.dm_to is None
        for private in ("archivehost", "archivewinner", "Private host", "Private winner"):
            assert private not in public.text
        session.commit()
    update, context, message = _request(finished_run, session_factory)
    update.callback_query.data = "nyf:7:1:postcard"
    await finale_archive.archive_callback(update, context)
    first = message.reply_photo.await_args.kwargs
    with session_factory() as session:
        inventory.unequip(session, 7, CosmeticSlot.MASCOT_COSTUME)
        companions.equip(session, 7, None)
        session.get_one(Player, 7).first_name = "Changed name"
        assert lifecycle.advance(session, END + timedelta(hours=1)) == []
        assert session.get_one(SeasonSnapshot, (1, "clubroom", "final")).data == frozen_room
        session.commit()
    await finale_archive.archive_callback(update, context)
    assert message.reply_photo.await_args.kwargs == first
    assert "Private host" in first["caption"]


async def test_mariadb_replays_the_real_finale_after_restart(mariadb, monkeypatch):
    engine, migration = mariadb
    command.upgrade(migration, "head")
    session_factory = make_session_factory(engine)
    monkeypatch.setattr(dispatch, "_handlers", {})
    starter = app.build_application(_config())
    try:
        _finish_run(session_factory)
    finally:
        await starter.bot_data["search_client"].aclose()

    with session_factory() as session:
        postcard = finale.snapshot_for_player(session, 1, 7)
        assert postcard is not None
        counts = tuple(postcard[key] for key in ("played", "hosted", "won"))
        assert counts == (2, 2, 0)
        assert all(type(count) is int for count in counts)
        assert session.get(SeasonSnapshot, (1, "clubroom", "final")) is not None
        assert story_store.owned_cards(session, 1, 7)

    restarted = app.build_application(_config())
    try:
        update, context, message = _request(restarted, session_factory)
        for view in ("postcard", "clubroom"):
            message.reply_photo.reset_mock()
            update.callback_query.data = f"nyf:7:1:{view}"
            await finale_archive.archive_callback(update, context)
            message.reply_photo.assert_awaited_once()
    finally:
        await restarted.bot_data["search_client"].aclose()
