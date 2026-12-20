"""Replay the Marathon and its Telegram outbox across a disposable database restart."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from PIL import Image
from sqlalchemy import func, select
from telegram.error import TelegramError

from nani_pix_bot import app
from nani_pix_bot.commands import finale_archive, newyear_archive
from nani_pix_bot.db import get_engine, session_scope
from nani_pix_bot.jobs import announcements, seasons
from nani_pix_bot.jobs.timers import _shared, rearm_pending_timeouts
from nani_pix_bot.jobs.timers.game_timeout import timeout_job_name
from nani_pix_bot.models import event_log
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.base import Base
from nani_pix_bot.models.bot_settings import BotSettings
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    Currency,
    CurrencyReason,
    EventType,
    GameStatus,
    OutboxKind,
    SeasonStatus,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonSnapshot
from nani_pix_bot.services import events, i18n
from nani_pix_bot.services.achievements import outbox
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import clock, state
from nani_pix_bot.services.seasons import (
    conversion,
    dispatch,
    finale,
    lifecycle,
    schedule,
    sleepy_glitch,
    story_store,
)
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
            return Mock(message_id=1)
        url = markup.inline_keyboard[0][0].url
        if not url or "?start=ny_e_1_" not in url:
            return None
        chapter = int(url.rsplit("_", 1)[1])
        assert kwargs["photo"]
        if chapter == 6 and not self.rejected:
            self.rejected.append(chapter)
            raise TelegramError("fixture refused delivery before acknowledgement")
        # Let the second drain contend while this send is still awaiting acknowledgement.
        await asyncio.sleep(0)
        self.delivered.append(chapter)
        return None


@pytest.fixture
def replay_config(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'story-replay.sqlite').as_posix()}"
    engine = get_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setattr(state, "datetime", Clock)
    monkeypatch.setattr(clock, "datetime", Clock)
    monkeypatch.setattr(_shared, "datetime", Clock)
    monkeypatch.setattr(seasons, "datetime", Clock)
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


async def _replay_until_closing(context):
    session_factory = context.bot_data["session_factory"]
    Clock.current = START - timedelta(days=1)
    with session_scope(session_factory) as session:
        session.add_all((Player(telegram_user_id=HOST), Player(telegram_user_id=BOT)))
        session.add(BotSettings(quiet_timezone="Europe/Moscow"))
        request = schedule.ScheduleRequest(finale.RUN_ID, START, END, HOST)
        season = schedule.schedule(session, request, Clock.current)
        assert season.status == SeasonStatus.SCHEDULED
    await seasons.season_boundary_callback(context)
    assert context.job_queue.run_once.call_args.kwargs["when"] == START

    Clock.current = START
    await seasons.season_boundary_callback(context)
    with session_scope(session_factory) as session:
        assert session.get_one(SeasonSchedule, 1).status == SeasonStatus.ACTIVE
        Clock.current = JAN_1 - timedelta(minutes=1)
        first = _activate(session, HOST)
        state.force_unsolved(first, cause="timeout")
        original = session.scalars(
            _game_events().where(event_log.EventLog.game_id == first.id)
        ).all()[-1]
        assert original.event_type == EventType.GAME_UNSOLVED
        for _ in range(2):
            events.emit(
                session,
                EventType.GAME_UNSOLVED,
                events.Involved(subject_id=HOST, game_id=first.id),
                **original.data,
            )
        assert (
            len(session.scalars(_game_events().where(event_log.EventLog.game_id == first.id)).all())
            == 2
        )
        for _ in range(79):
            state.force_unsolved(_activate(session, BOT), cause="timeout")
        assert story_store.read_progress(session, 1).chapters == {1, 2, 3, 4, 5}
        Clock.current = JAN_1
        lifecycle.advance(session, Clock.current)

        Clock.current = JAN_1 + timedelta(days=2)
        for _ in range(69):
            state.force_unsolved(_activate(session, BOT), cause="timeout")
        Clock.current = END - timedelta(days=2) + timedelta(minutes=10)
        pending = _activate(session, HOST)
        image = BytesIO()
        Image.new("RGB", (320, 180)).save(image, format="JPEG")
        pending.original_image = image.getvalue()
        game_id = pending.id
    Clock.current = END
    await seasons.season_boundary_callback(context)
    return game_id


def _context(application, transport):
    bot = AsyncMock()
    bot.send_photo.side_effect = transport.send
    bot.send_message.side_effect = transport.send
    context = MagicMock(
        application=application,
        bot=bot,
        bot_data={**application.bot_data, "bot_username": "test_nani_bot"},
        job=None,
    )
    context.job_queue.get_jobs_by_name.return_value = []
    return context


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
    postcard = finale.snapshot_for_player(session, 1, HOST)
    assert postcard is not None
    return count, album, clubroom, postcard


def _chapter_milestones(session):
    rows = session.execute(
        select(SeasonSnapshot.key, SeasonSnapshot.data).where(
            SeasonSnapshot.season_id == 1, SeasonSnapshot.kind == "marathon_chapter"
        )
    )
    return {int(chapter): data["games"] for chapter, data in rows}


def _game_events():
    return (
        select(event_log.EventLog)
        .join(Game, Game.id == event_log.EventLog.game_id)
        .where(
            Game.season_id == 1,
            event_log.EventLog.event_type.in_((EventType.GAME_ACTIVATED, EventType.GAME_UNSOLVED)),
        )
        .order_by(event_log.EventLog.id)
    )


def _game_counts(session, completed):
    status_rows = session.execute(
        select(Game.status, func.count()).where(Game.season_id == 1).group_by(Game.status)
    )
    statuses = {status.value: count for status, count in status_rows}
    assert statuses == (
        {"unsolved": completed, "active": 1} if completed < 150 else {"unsolved": 150}
    )
    ordinals = list(
        session.scalars(
            select(SeasonGameCompletion.ordinal)
            .where(SeasonGameCompletion.season_id == 1)
            .order_by(SeasonGameCompletion.ordinal)
        )
    )
    assert ordinals == list(range(1, completed + 1))
    persisted = session.scalars(_game_events()).all()
    event_keys = {(event.event_type, event.game_id) for event in persisted}
    duplicates = len(persisted) - len(event_keys)
    assert duplicates == 0
    assert len(persisted) == 150 + completed
    return {
        "statuses": statuses,
        "completions": len(ordinals),
        "game_events": len(persisted),
        "duplicate_game_events": duplicates,
    }


def _conversion(session, game_id, coins_before, ledger_boundary):
    rows = session.scalars(
        select(CurrencyTransfer)
        .where(CurrencyTransfer.season_id == 1, CurrencyTransfer.id > ledger_boundary)
        .order_by(CurrencyTransfer.id)
    ).all()
    (late_payment,) = [
        row for row in rows if row.game_id == game_id and row.reason == CurrencyReason.SEASON_HOST
    ]
    assert (late_payment.currency, late_payment.to_player_id, late_payment.amount) == (
        Currency.SEASON,
        HOST,
        15,
    )
    debit, credit = [row for row in rows if row.reason == CurrencyReason.SEASON_CONVERSION]
    other_credits = {
        row.reason: row.amount
        for row in rows
        if row.currency == Currency.SEASON
        and row.to_player_id == HOST
        and row.id != late_payment.id
    }
    assert (debit.currency, debit.from_player_id, debit.amount) == (
        Currency.SEASON,
        HOST,
        coins_before + late_payment.amount + sum(other_credits.values()),
    )
    assert (credit.currency, credit.to_player_id, credit.amount) == (
        Currency.BASE,
        HOST,
        debit.amount // 2,
    )
    assert late_payment.id < debit.id < credit.id
    assert wallet.balance(session, HOST, 1) == wallet.balance(session, BOT, 1) == 0
    summary = conversion.summary(session, 1)
    assert summary == conversion.Converted(1, debit.amount, credit.amount)
    return {
        **asdict(summary),
        "late_host_coins": late_payment.amount,
        "other_late_season_credits": other_credits,
        "host_base_after": wallet.balance(session, HOST),
        "bot_base_after": wallet.balance(session, BOT),
        "host_season_after": wallet.balance(session, HOST, 1),
        "bot_season_after": wallet.balance(session, BOT, 1),
        "ledger_rows": 2,
    }


async def _run_rearmed_timeout(context, factory, game_id):
    await rearm_pending_timeouts(context.job_queue, factory)
    (timeout,) = [
        call
        for call in context.job_queue.run_once.call_args_list
        if call.kwargs.get("name") == timeout_job_name(game_id)
    ]
    assert timeout.kwargs["when"] == 0
    context.job = Mock(data=game_id, name=timeout.kwargs["name"])
    await timeout.args[0](context)
    await timeout.args[0](context)
    context.job = None
    with factory() as session:
        game = session.get_one(Game, game_id)
        assert game.status == GameStatus.UNSOLVED
        assert events.as_utc(game.ended_at) == Clock.current
        assert game.original_image is None
        assert session.get_one(SeasonSchedule, 1).status == SeasonStatus.ENDED


async def test_all_nine_chapters_recover_and_replay_after_restart(
    replay_config, monkeypatch, record_property
):
    transport = StoryDelivery()
    async with _boot(replay_config, monkeypatch) as first:
        factory = first.bot_data["session_factory"]
        context = _context(first, transport)
        game_id = await _replay_until_closing(context)
        await _drain_all(context, stop_after_rejection=transport)
        assert transport.delivered == [1, 2, 3, 4, 5]
        assert transport.rejected == [6]
        with factory() as session:
            assert session.get_one(SeasonSchedule, 1).status == SeasonStatus.CLOSING
            assert story_store.read_progress(session, 1).games == 149
            assert finale.archived_season(session) is None
            closing_counts = _game_counts(session, completed=149)
            coins_before = wallet.balance(session, HOST, 1)
            assert coins_before > 0
            ledger_boundary = session.scalar(select(func.max(CurrencyTransfer.id)))
            assert ledger_boundary is not None
            assert conversion.summary(session, 1) == conversion.Converted(0, 0, 0)
            assert events.as_utc(
                session.get_one(Game, game_id).scheduled_end_at
            ) == END + timedelta(minutes=10)
            rows = _story_rows(session)
            assert [row.posted_at is not None for row in rows] == [True] * 5 + [False] * 3
            assert [row.attempts for row in rows] == [0, 0, 0, 0, 0, 1, 0, 0]

    async with _boot(replay_config, monkeypatch) as restarted:
        factory = restarted.bot_data["session_factory"]
        context = _context(restarted, transport)
        Clock.current = END + timedelta(minutes=10)
        await _run_rearmed_timeout(context, factory, game_id)
        await seasons.season_boundary_callback(context)
        with factory() as session:
            final_counts = _game_counts(session, completed=150)
            money = _conversion(session, game_id, coins_before, ledger_boundary)
            state_before = _archive_state(session)
            assert state_before[0].games == 150
            assert state_before[0].chapters == set(range(1, 10))
            assert len(state_before[1]) == 20
            assert state_before[2]["stage"] == state_before[2]["completed"] == 150
            assert set(state_before[2]["captions"]) == {"en", "ru"}
            milestones = _chapter_milestones(session)
            assert milestones == {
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

        await asyncio.gather(announcements.drain(context), announcements.drain(context))
        await _drain_all(context)
        await announcements.drain(context)
        assert transport.delivered == list(range(1, 10))
        assert transport.rejected == [6]

    async with _boot(replay_config, monkeypatch) as archive:
        factory = archive.bot_data["session_factory"]
        update, archive_context, message = _request(archive, factory)
        update.callback_query.data = "nyf:7:1:postcard"
        await finale_archive.archive_callback(update, archive_context)
        message.reply_photo.assert_awaited_once()
        message.reply_photo.reset_mock()
        update.callback_query.data = "ny:e:1:7:9"
        await newyear_archive.archive_callback(update, archive_context)
        assert (
            i18n.t("marathon.chapter.9.title", "en")
            in message.reply_photo.await_args.kwargs["caption"]
        )
        update.callback_query.data = "nyf:7:1:album"
        await finale_archive.archive_callback(update, archive_context)
        assert "20/36" in message.reply_text.await_args.args[0]
        context = _context(archive, transport)
        await announcements.drain(context)
        assert context.bot.send_photo.await_count == 0
        assert context.bot.send_message.await_count == 0
        with factory() as session:
            assert _archive_state(session) == state_before
            assert _conversion(session, game_id, coins_before, ledger_boundary) == money
            assert len(_story_rows(session)) == 9
            assert all(row.posted_at is not None for row in _story_rows(session))

    record_property(
        "lifecycle",
        json.dumps(
            {
                "closing": closing_counts,
                "closed": final_counts,
                "milestones": milestones,
                "host_season_before_late_result": coins_before,
                "conversion": money,
                "story_accepted": transport.delivered,
                "story_rejected_before_ack": transport.rejected,
                "archive_cards": len(state_before[1]),
            }
        ),
    )
