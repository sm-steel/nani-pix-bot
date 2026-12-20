"""Replay the Marathon and its Telegram outbox across a disposable database restart."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from sqlalchemy import select
from telegram.error import TelegramError

from nani_pix_bot import app
from nani_pix_bot.commands import finale_archive, newyear_archive
from nani_pix_bot.db import get_engine, session_scope
from nani_pix_bot.jobs import announcements
from nani_pix_bot.models import event_log
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.base import Base
from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.enums import GameStatus, OutboxKind, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonSnapshot
from nani_pix_bot.services import i18n
from nani_pix_bot.services.achievements import outbox
from nani_pix_bot.services.game import state
from nani_pix_bot.services.seasons import dispatch, finale, lifecycle, sleepy_glitch, story_store
from tests.commands.test_finale_integration import _request
from tests.test_app import _config

START = datetime(2026, 12, 25, 21, tzinfo=UTC)
JAN_1 = datetime(2026, 12, 31, 21, tzinfo=UTC)
END = datetime(2027, 1, 10, 21, tzinfo=UTC)
HOST = 7
BOT = 99


class Clock(datetime):
    current: datetime = START

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


@dataclass
class StoryDelivery:
    delivered: list[int] = field(default_factory=list)
    rejected: list[int] = field(default_factory=list)

    async def send(self, **kwargs):
        markup = kwargs.get("reply_markup")
        if markup is None:
            return
        url = markup.inline_keyboard[0][0].url
        if not url or "?start=ny_e_1_" not in url:
            return
        chapter = int(url.rsplit("_", 1)[1])
        assert kwargs["photo"]
        if chapter == 6 and not self.rejected:
            self.rejected.append(chapter)
            raise TelegramError("fixture refused delivery before acknowledgement")
        # Let the second drain contend while this send is still awaiting acknowledgement.
        await asyncio.sleep(0)
        self.delivered.append(chapter)


@pytest.fixture
def replay_config(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'story-replay.sqlite').as_posix()}"
    engine = get_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setattr(state, "datetime", Clock)
    monkeypatch.setattr(event_log, "datetime", Clock)
    monkeypatch.setattr(announcements, "datetime", Clock)
    monkeypatch.setattr(announcements, "fetch_avatar", AsyncMock(return_value=None))
    monkeypatch.setattr(sleepy_glitch, "roll", Mock(return_value=None))
    return _config(database_url=url)


@asynccontextmanager
async def _boot(config, monkeypatch):
    monkeypatch.setattr(dispatch, "_handlers", {})
    monkeypatch.setattr(announcements, "_DRAIN_LOCK", asyncio.Lock())
    application = app.build_application(config)
    try:
        yield application
    finally:
        for key in ("search_client", "tmdb_client", "tenrai_client", "mal_client"):
            await application.bot_data[key].aclose()
        application.bot_data["session_factory"].kw["bind"].dispose()


def _activate(session, starter):
    game = Game(starter_id=starter, hard_mode=starter == BOT, status=GameStatus.SETUP)
    session.add(game)
    session.flush()
    state.activate_game(session, game)
    return game


def _replay_until_closing(session_factory):
    with session_scope(session_factory) as session:
        season = SeasonSchedule(
            id=1,
            run_id=finale.RUN_ID,
            start_at=START,
            end_at=END,
            created_by=HOST,
            status=SeasonStatus.SCHEDULED,
        )
        session.add_all((season, Player(telegram_user_id=HOST), Player(telegram_user_id=BOT)))
        session.add(BotSettings(quiet_timezone="Europe/Moscow"))
        Clock.current = START
        lifecycle.advance(session, START)

        Clock.current = JAN_1 - timedelta(minutes=1)
        for starter in (HOST,) + (BOT,) * 79:
            state.force_unsolved(_activate(session, starter), cause="timeout")
        assert story_store.read_progress(session, 1).chapters == {1, 2, 3, 4, 5}
        Clock.current = JAN_1
        lifecycle.advance(session, Clock.current)

        Clock.current = JAN_1 + timedelta(days=2)
        for _ in range(69):
            state.force_unsolved(_activate(session, BOT), cause="timeout")
        Clock.current = END - timedelta(minutes=1)
        pending = _activate(session, HOST)
        Clock.current = END
        lifecycle.advance(session, END)
        assert season.status == SeasonStatus.CLOSING
        assert story_store.read_progress(session, 1).games == 149
        assert finale.archived_season(session) is None
        return pending.id


def _context(application, transport):
    bot = AsyncMock()
    bot.send_photo.side_effect = transport.send
    bot.send_message.side_effect = transport.send
    return MagicMock(bot=bot, bot_data={**application.bot_data, "bot_username": "test_nani_bot"})


def _pending_count(context):
    with context.bot_data["session_factory"]() as session:
        return len(outbox.pending(session, 1000))


async def _drain_all(context, *, stop_after_rejection: StoryDelivery | None = None):
    while before := _pending_count(context):
        await announcements.drain(context)
        if stop_after_rejection is not None and stop_after_rejection.rejected:
            return
        assert _pending_count(context) < before


def _story_rows(session):
    return list(
        session.scalars(
            select(AnnouncementOutbox)
            .where(AnnouncementOutbox.kind == OutboxKind.MARATHON_STORY)
            .order_by(AnnouncementOutbox.id)
        )
    )


def _archive_state(session):
    count = story_store.read_progress(session, 1)
    album = story_store.owned_cards(session, 1, HOST)
    clubroom = session.get_one(SeasonSnapshot, (1, "clubroom", "final")).data
    return count, album, clubroom


def _chapter_milestones(session):
    rows = session.execute(
        select(SeasonSnapshot.key, SeasonSnapshot.data).where(
            SeasonSnapshot.season_id == 1, SeasonSnapshot.kind == "marathon_chapter"
        )
    )
    return {int(chapter): data["games"] for chapter, data in rows}


async def test_all_nine_chapters_recover_and_replay_after_restart(replay_config, monkeypatch):
    transport = StoryDelivery()
    async with _boot(replay_config, monkeypatch) as first:
        factory = first.bot_data["session_factory"]
        game_id = _replay_until_closing(factory)
        await _drain_all(_context(first, transport), stop_after_rejection=transport)
        assert transport.delivered == [1, 2, 3, 4, 5]
        assert transport.rejected == [6]
        with factory() as session:
            rows = _story_rows(session)
            assert [row.posted_at is not None for row in rows] == [True] * 5 + [False] * 3
            assert [row.attempts for row in rows] == [0, 0, 0, 0, 0, 1, 0, 0]

    async with _boot(replay_config, monkeypatch) as restarted:
        factory = restarted.bot_data["session_factory"]
        Clock.current = END + timedelta(minutes=10)
        with session_scope(factory) as session:
            state.force_unsolved(session.get_one(Game, game_id), cause="timeout")
            state_before = _archive_state(session)
            assert state_before[0].games == 150
            assert state_before[0].chapters == set(range(1, 10))
            assert len(state_before[1]) == 20
            assert state_before[2]["stage"] == state_before[2]["completed"] == 150
            assert set(state_before[2]["captions"]) == {"en", "ru"}
            assert _chapter_milestones(session) == {
                1: 0,
                2: 10,
                3: 25,
                4: 40,
                5: 60,
                6: 80,
                7: 100,
                8: 125,
                9: 150,
            }
            assert [row.payload["chapters"] for row in _story_rows(session)] == [
                [chapter] for chapter in range(1, 10)
            ]

        context = _context(restarted, transport)
        await asyncio.gather(announcements.drain(context), announcements.drain(context))
        await _drain_all(context)
        await announcements.drain(context)
        assert transport.delivered == list(range(1, 10))
        assert transport.rejected == [6]

        update, archive_context, message = _request(restarted, factory)
        update.callback_query.data = "ny:e:1:7:9"
        await newyear_archive.archive_callback(update, archive_context)
        assert (
            i18n.t("marathon.chapter.9.title", "en")
            in message.reply_photo.await_args.kwargs["caption"]
        )
        update.callback_query.data = "nyf:7:1:album"
        await finale_archive.archive_callback(update, archive_context)
        assert "20/36" in message.reply_text.await_args.args[0]
        with factory() as session:
            assert _archive_state(session) == state_before
            assert len(_story_rows(session)) == 9
            assert all(row.posted_at is not None for row in _story_rows(session))
