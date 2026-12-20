"""Tests for app.py's wiring. build_application() itself is exercised
directly (no network calls happen building an Application/registering
handlers) — main()'s actual polling loop is not something a unit test
should run."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from cryptography.fernet import Fernet
from telegram.error import BadRequest, Conflict, Forbidden, NetworkError
from telegram.ext import Application, CallbackQueryHandler, ContextTypes, TypeHandler

from nani_pix_bot import app, db
from nani_pix_bot.commands import (
    finale_archive,
    game_flow,
    grant_item_picker,
    leaderboard,
    quiet_hours,
    refund_picker,
    setwinner_picker,
    standings_dm,
    tip,
    wrapped,
)
from nani_pix_bot.commands.achievements import (
    someone_else_picker as achievements_someone_else_picker,
)
from nani_pix_bot.commands.dm_start import (
    pick_callback_handler,
    screenshot_gallery_callback_handler,
    screenshot_search_again_callback_handler,
    screenshot_search_pick_callback_handler,
    screenshot_source_callback_handler,
    screenshot_upload_instead_callback_handler,
)
from nani_pix_bot.commands.dm_start._shared import client_for_source
from nani_pix_bot.commands.helpers import log_scope, paging, player_tracking
from nani_pix_bot.commands.profile import someone_else_picker as profile_someone_else_picker
from nani_pix_bot.commands.season_entries import DESTINATIONS
from nani_pix_bot.config import Config
from nani_pix_bot.jobs.reveal import RevealCache
from nani_pix_bot.models.enums import Provider
from tests.conftest import LogLine

_VALID_TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"  # noqa: S105 - test fixture, not a real token


def _config(**overrides) -> Config:
    defaults: dict[str, Any] = {
        "bot_token": _VALID_TOKEN,
        "group_chat_id": -100555,
        "game_topic_id": 7,
        "admin_user_ids": [],
        "log_level": "INFO",
        "telegram_proxy_url": None,
        "tmdb_read_access_token": None,
        "mal_client_id": None,
        "mal_client_secret": None,
        "mal_redirect_uri": None,
        "mal_token_encryption_key": None,
        "database_url": "sqlite:///:memory:",
    }
    defaults.update(overrides)
    return Config(**defaults)


def test_build_application_populates_bot_data() -> None:
    application = app.build_application(_config())

    assert application.bot_data["group_chat_id"] == -100555
    assert application.bot_data["game_topic_id"] == 7
    assert application.bot_data["session_factory"] is not None
    assert application.bot_data["search_client"] is not None
    assert "shikimori_client" not in application.bot_data
    assert application.bot_data["mal_client"] is not None
    assert application.bot_data["mal_client_id"] is None
    assert application.bot_data["mal_client_secret"] is None
    assert application.bot_data["mal_redirect_uri"] is None
    assert application.bot_data["mal_token_encryption_key"] is None


async def test_application_uses_and_closes_a_shikimori_only_client() -> None:
    application = app.build_application(
        _config(shikimori_proxy_url="http://example-user:example-password@proxy.example:8888")
    )
    context = ContextTypes.DEFAULT_TYPE(application)
    client = application.bot_data["shikimori_client"]
    assert client_for_source(context, Provider.SHIKIMORI) is client
    assert client_for_source(context, Provider.ANILIST) is application.bot_data["search_client"]
    assert client_for_source(context, Provider.TMDB) is application.bot_data["tmdb_client"]
    assert client_for_source(context, Provider.TENRAI) is application.bot_data["tenrai_client"]
    await app._post_shutdown(application)
    assert client.is_closed


def test_build_application_registers_every_command() -> None:
    application = app.build_application(_config())

    registered_commands = {
        command
        for group in application.handlers.values()
        for handler in group
        for command in getattr(handler, "commands", [])
    }
    assert registered_commands == {
        "guess",
        "bounty",
        "sharpen",
        "correct",
        "skip",
        "pass",
        "stop",
        "leaderboard",
        "language",
        "start",
        "help",
        "newgame",
        "stageconfig",
        "setstageconfig",
        "setstage",
        "setgamesenabled",
        "setautostart",
        "timezone",
        "quiethours",
        "season",
        "grantitem",
        "version",
        "linkmal",
        "unlinkmal",
        "balance",
        "inventory",
        "profile",
        "shop",
        "seasonpass",
        "seasonshop",
        "tip",
        "hex",
        "hexes",
        "omikuji",
        "candles",
        "pixelconfig",
        "partialmatch",
        "refund",
        "setwinner",
        "achievements",
        "standings",
        "history",
        "status",
        "title",
        "cosmetics",
        "marathon",
        "album",
        "companions",
        "room",
        "clubroom",
        "friends",
        "trophies",
        "gifts",
        "wrapped",
    }


def test_season_commands_and_callbacks_are_registered_once() -> None:
    application = app.build_application(_config())
    handlers = [handler for group in application.handlers.values() for handler in group]
    assert set(application.bot_data["season_entries"]) == set(DESTINATIONS)
    assert application.bot_data["rooms"] is not None
    assert application.bot_data["clubroom"] is not None
    assert application.bot_data["season_entries"]["wrapped"] is wrapped.season_entry
    for name in DESTINATIONS:
        assert sum(name in getattr(handler, "commands", ()) for handler in handlers) == 1
    for prefix in ("ny27:", "ny:", "ny-social:", "nyg:", "nyt:", "nyf:", "r27:", "r27p:", "c27:"):
        assert (
            sum(
                isinstance(handler, CallbackQueryHandler)
                and getattr(handler.pattern, "pattern", None) == f"^{prefix}"
                for handler in handlers
            )
            == 1
        )
    assert sum(handler.callback is finale_archive.archive_callback for handler in handlers) == 1


def test_pick_callback_handler_pattern_matches_every_providers_prefix() -> None:
    # Regression: tenrai/tmdb were added to the search/pick flow (and
    # their own *_pick: keyboard prefixes) without this pattern being
    # updated, so tapping a Tenrai/TMDB result button silently did
    # nothing — the callback query never reached the handler at all.
    #
    # Driven off Provider rather than a hand-written list of four, for
    # the same reason app.py now builds the pattern that way: a list
    # here would be one more copy of the vocabulary, and would go stale
    # in exactly the same silent way the pattern itself did.
    application = app.build_application(_config())
    handlers = [
        handler
        for group in application.handlers.values()
        for handler in group
        if isinstance(handler, CallbackQueryHandler) and handler.callback is pick_callback_handler
    ]
    assert len(handlers) == 1
    pattern = handlers[0].pattern
    assert isinstance(pattern, re.Pattern)
    pick_examples = (*(f"{provider}_pick:1" for provider in Provider), "search_retry")
    for data in pick_examples:
        assert pattern.match(data), f"{data!r} should match the pick-callback pattern"


def test_screenshot_callback_handlers_match_only_their_own_prefix() -> None:
    # Regression, same class of bug as the pick-callback pattern test
    # above: five screenshot-flow callback prefixes are each registered
    # as their own CallbackQueryHandler with its own regex — a typo'd
    # or overlapping pattern would either silently swallow taps meant
    # for a different handler, or (as happened with tenrai/tmdb above)
    # never reach any handler at all, and nothing else would catch it.
    application = app.build_application(_config())
    handlers_by_callback = {
        handler.callback: handler
        for group in application.handlers.values()
        for handler in group
        if isinstance(handler, CallbackQueryHandler)
    }

    examples_by_handler = {
        screenshot_upload_instead_callback_handler: ["screenshot:upload"],
        screenshot_source_callback_handler: ["screenshot_source:shikimori"],
        screenshot_gallery_callback_handler: [
            "screenshot_pick:shikimori:0",
            "screenshot_more:shikimori:5",
        ],
        screenshot_search_again_callback_handler: ["screenshot_search_again:tmdb"],
        screenshot_search_pick_callback_handler: ["screenshot_search_pick:tmdb:209867"],
    }
    # handler.callback's static type is a bare Callable (no __name__
    # guarantee), so names are looked up through this dict rather than
    # calling .__name__ on it directly — built from our own literal,
    # concretely-typed function objects above, which do have one.
    names = {callback: callback.__name__ for callback in examples_by_handler}
    for callback in examples_by_handler:
        assert callback in handlers_by_callback, f"{names[callback]} isn't registered"

    for callback, examples in examples_by_handler.items():
        pattern = handlers_by_callback[callback].pattern
        assert isinstance(pattern, re.Pattern)
        for data in examples:
            assert pattern.match(data), f"{data!r} should match {names[callback]}'s pattern"
            for other_callback, other_handler in handlers_by_callback.items():
                if other_callback is callback:
                    continue
                other_pattern = other_handler.pattern
                if not isinstance(other_pattern, re.Pattern):
                    continue
                other_name = names.get(other_callback, repr(other_callback))
                assert not other_pattern.match(data), (
                    f"{data!r} (meant for {names[callback]}) also matches {other_name}'s pattern"
                )


def test_build_application_succeeds_with_a_proxy_configured() -> None:
    # Exercises ApplicationBuilder().proxy()/.get_updates_proxy() without
    # inspecting httpx/PTB internals, which are private and version-fragile.
    application = app.build_application(_config(telegram_proxy_url="http://user:pass@host:8888"))

    assert application.bot.token == _VALID_TOKEN


def test_build_application_configures_a_larger_get_updates_pool() -> None:
    # Same "don't inspect PTB internals" precedent as the proxy test above
    # — HTTPXRequest doesn't expose connection_pool_size as a public
    # attribute, so this just proves .get_updates_connection_pool_size()
    # is a real builder method that doesn't blow up, not the resulting
    # pool's actual behavior (see issue #51).
    application = app.build_application(_config())

    assert application.bot.token == _VALID_TOKEN


async def test_a_job_armed_before_the_scheduler_starts_still_runs() -> None:
    """#336: every job is armed in _post_init, before PTB starts the
    JobQueue's scheduler — behind get_me, the command-menu refresh and
    start_polling. APScheduler's default misfire grace is 1 s, so a slow
    start (1.46 s on the 1.14.1 deploy) skipped the period job's startup
    run, and nothing re-armed it. Overdue deadlines re-armed by
    rearm_pending_timeouts are clamped to 0 and race the same way. A job
    armed in the past is what the scheduler sees in both cases."""
    application = app.build_application(_config())
    job_queue = application.job_queue
    assert job_queue is not None
    ran = asyncio.Event()

    async def callback(_context: ContextTypes.DEFAULT_TYPE) -> None:
        ran.set()

    job_queue.run_once(callback, when=datetime.now(UTC) - timedelta(seconds=5))
    await job_queue.start()
    try:
        await asyncio.wait_for(ran.wait(), timeout=2)
    finally:
        await job_queue.stop(wait=False)
        await app._post_shutdown(application)


def test_build_application_registers_an_error_handler() -> None:
    application = app.build_application(_config())

    assert len(application.error_handlers) == 1


async def test_error_handler_logs_network_errors_as_a_warning(
    log_records: list[LogLine],
) -> None:
    context = MagicMock()
    context.error = NetworkError("connection reset")

    await app._error_handler(cast(object, "some update"), cast(ContextTypes.DEFAULT_TYPE, context))

    assert [(line.level, line.message) for line in log_records] == [
        ("WARNING", "network error talking to Telegram: connection reset")
    ]


@pytest.mark.parametrize(
    "error",
    [BadRequest("Message is too long"), Forbidden("Bot was blocked")],
)
async def test_error_handler_logs_telegram_request_failures_as_errors(
    log_records: list[LogLine], error: Exception
) -> None:
    context = MagicMock(error=error)

    await app._error_handler(cast(object, "some update"), cast(ContextTypes.DEFAULT_TYPE, context))

    assert [(line.level, line.message) for line in log_records] == [
        ("ERROR", f"Telegram error: {error}")
    ]
    assert log_records[0].extra["error"] == error


async def test_error_handler_logs_a_conflict_as_a_warning(log_records: list[LogLine]) -> None:
    # A 409 Conflict self-heals on its own (see the 2026-09-13 incident) —
    # it's not a bug, so it shouldn't be logged as one.
    context = MagicMock()
    context.error = Conflict("terminated by other getUpdates request")

    await app._error_handler(cast(object, "some update"), cast(ContextTypes.DEFAULT_TYPE, context))

    assert [(line.level, line.message) for line in log_records] == [
        ("WARNING", "Telegram polling conflict: terminated by other getUpdates request")
    ]


async def test_error_handler_logs_anything_else_as_an_error(
    log_records: list[LogLine],
) -> None:
    context = MagicMock()
    context.error = ValueError("a real bug")

    await app._error_handler(cast(object, "some update"), cast(ContextTypes.DEFAULT_TYPE, context))

    assert [(line.level, line.message) for line in log_records] == [
        ("ERROR", "unhandled exception while processing update: some update")
    ]


def test_build_application_registers_player_tracking_before_the_commands() -> None:
    """Ordering is the whole point: a /correct that names a user the bot
    has just seen must find them already recorded, so the tracking
    handler has to run in an earlier group than the command handlers."""
    application = app.build_application(_config())

    tracking_handlers = [
        handler
        for handler in application.handlers[app._PLAYER_TRACKING_GROUP]
        if isinstance(handler, TypeHandler)
    ]
    assert len(tracking_handlers) == 1
    assert tracking_handlers[0].callback is player_tracking.remember_user

    command_groups = {
        group
        for group, handlers in application.handlers.items()
        for handler in handlers
        if getattr(handler, "commands", None)
    }
    assert command_groups
    assert min(command_groups) > app._PLAYER_TRACKING_GROUP


def test_build_application_resets_the_log_context_before_anything_else() -> None:
    """Issue #230: every update starts from a fresh log context, so the
    first handler to run for it must be the one that resets it."""
    application = app.build_application(_config())

    first_group = min(application.handlers)
    (handler,) = application.handlers[first_group]
    assert isinstance(handler, TypeHandler)
    assert handler.callback is log_scope.bind_update
    assert first_group < app._PLAYER_TRACKING_GROUP


async def test_post_shutdown_closes_all_four_search_clients() -> None:
    """They're process-lifetime objects in production, but every test
    that builds an Application leaks four of them otherwise."""
    application = app.build_application(_config())
    search_client = application.bot_data["search_client"]
    tmdb_client = application.bot_data["tmdb_client"]
    tenrai_client = application.bot_data["tenrai_client"]
    mal_client = application.bot_data["mal_client"]

    await app._post_shutdown(application)

    assert search_client.is_closed
    assert tmdb_client.is_closed
    assert tenrai_client.is_closed
    assert mal_client.is_closed


def test_build_application_warns_once_when_the_tmdb_token_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is optional by design, but without this a fresh clone
    just shows an identification method that can only ever 401."""
    warnings = []
    monkeypatch.setattr(app.logger, "warning", lambda *args: warnings.append(args))

    app.build_application(_config(tmdb_read_access_token=None))

    assert len(warnings) == 1
    assert "TMDB_READ_ACCESS_TOKEN" in warnings[0][0]


def _full_mal_config(**overrides) -> Config:
    """A config with all four MAL settings (and the TMDB token, so its
    own unrelated warning doesn't show up in these assertions)."""
    defaults: dict[str, Any] = {
        "tmdb_read_access_token": "tmdb-token-placeholder",
        "mal_client_id": "cid",
        "mal_client_secret": "csecret",
        "mal_redirect_uri": "https://example.com/cb",
        "mal_token_encryption_key": Fernet.generate_key().decode(),
    }
    defaults.update(overrides)
    return _config(**defaults)


def test_build_application_warns_about_a_partial_mal_config(
    log_records: list[LogLine],
) -> None:
    """The four MAL settings are optional together, never individually —
    with only some set, a player could reach a linking flow that cannot
    finish (and spend their one-time MAL authorization code doing it)."""
    app.build_application(_full_mal_config(mal_token_encryption_key=None))

    warnings = [line for line in log_records if line.level == "WARNING"]
    assert len(warnings) == 1
    assert "MAL_TOKEN_ENCRYPTION_KEY missing or unusable" in warnings[0].message
    assert warnings[0].extra["missing"] == "MAL_TOKEN_ENCRYPTION_KEY"


def test_build_application_says_nothing_about_mal_when_all_four_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logged = []
    for level in ("debug", "info", "warning", "error"):
        monkeypatch.setattr(app.logger, level, lambda *args: logged.append(args))

    app.build_application(_full_mal_config())

    assert not logged


def test_build_application_rejects_a_malformed_mal_encryption_key(
    log_records: list[LogLine],
) -> None:
    """token_crypto builds its Fernet lazily inside encrypt()/decrypt(),
    so a bad key used to surface only on a player's first real write —
    after their authorization code was already spent. Checked once at
    boot instead, and linking is disabled rather than left to explode."""
    # Deliberately not a real Fernet key. Bound to a local first so ruff's
    # S106 (hardcoded password in a keyword argument) doesn't fire on a
    # literal passed straight into `mal_token_encryption_key=`.
    malformed = "not-a-key"
    application = app.build_application(_full_mal_config(mal_token_encryption_key=malformed))

    errors = [line for line in log_records if line.level == "ERROR"]
    assert len(errors) == 1
    assert "MAL_TOKEN_ENCRYPTION_KEY" in errors[0].message
    # Rejected, not stored — so mal_configured() is False and the "My MAL
    # List" button stays hidden instead of dead-ending a player.
    assert application.bot_data["mal_token_encryption_key"] is None


def test_build_application_says_nothing_about_a_tmdb_token_that_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No warning when it's configured — and the repo is public, so no
    log line may ever carry the token itself either."""
    logged = []
    for level in ("debug", "info", "warning", "error"):
        monkeypatch.setattr(app.logger, level, lambda *args: logged.append(args))
    token = "tmdb-token-placeholder"  # noqa: S105 - test fixture, not a real token

    app.build_application(_config(tmdb_read_access_token=token))

    assert not logged


def test_timezone_callback_handler_is_registered_for_its_prefix() -> None:
    application = app.build_application(_config())
    matching = [
        handler
        for group in application.handlers.values()
        for handler in group
        if isinstance(handler, CallbackQueryHandler)
        and handler.callback is quiet_hours.timezone_callback_handler
    ]
    assert len(matching) == 1
    pattern = matching[0].pattern
    assert isinstance(pattern, re.Pattern)
    assert pattern.match("set_timezone:Europe/Moscow")
    assert not pattern.match("set_language:RU")


def _callback_for(application: Any, data: str) -> object | None:
    """The callback of the first CallbackQueryHandler whose pattern matches."""
    for group in application.handlers.values():
        for handler in group:
            if not isinstance(handler, CallbackQueryHandler):
                continue
            pattern = handler.pattern
            if isinstance(pattern, re.Pattern) and pattern.match(data):
                return handler.callback
    return None


def test_paged_views_route_their_taps_to_their_own_handlers() -> None:
    application = app.build_application(_config())

    assert _callback_for(application, standings_dm.feed_data(1)) is standings_dm.standings_callback
    assert _callback_for(application, leaderboard.page_data(1)) is leaderboard.leaderboard_callback
    assert _callback_for(application, paging.NOOP) is paging.noop_callback


def test_player_pickers_route_their_taps_to_their_own_handlers() -> None:
    application = app.build_application(_config())

    assert _callback_for(application, "tip:1:0:t:2") is tip.tip_callback
    assert _callback_for(application, "cor:1:5:t:2") is game_flow.correct_callback
    assert _callback_for(application, "skp:1:o") is game_flow.skip_callback
    assert _callback_for(application, "sw:1:5:t:2") is setwinner_picker.setwinner_callback
    assert _callback_for(application, "rfp:1:t:2") is refund_picker.refund_picker_callback
    assert _callback_for(application, "gi:1:#3:t:2") is grant_item_picker.grant_item_callback
    assert (
        _callback_for(application, "prs:1:o")
        is profile_someone_else_picker.profile_someone_else_callback
    )
    assert (
        _callback_for(application, "acs:1:t:2")
        is achievements_someone_else_picker.achievements_someone_else_callback
    )


async def test_post_init_starts_the_reveal_worker_then_reloads_the_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#295: the worker and cache exist before the slot is reloaded (the
    reload re-renders through them), and start_worker warms the worker up
    itself, so _post_init must not warm it a second time."""
    calls: list[str] = []

    async def fake_rearm(*_args) -> None:
        calls.append("rearm")

    def fake_start(bot_data) -> None:
        calls.append("start")
        assert isinstance(bot_data["reveal_cache"], RevealCache)

    async def fake_reload(_application) -> None:
        calls.append("reload")

    monkeypatch.setattr(app, "rearm_pending_timeouts", fake_rearm)
    monkeypatch.setattr(app, "schedule_outbox_drain", lambda *_: None)
    monkeypatch.setattr(app, "schedule_period_job", lambda *_: None)
    monkeypatch.setattr(app, "refresh_command_menu", AsyncMock())
    monkeypatch.setattr(app, "start_worker", fake_start)
    monkeypatch.setattr(app.reveal, "reload_on_startup", fake_reload)
    monkeypatch.setattr(app.settings, "get_language", lambda _session: "en")
    bot = MagicMock()
    bot.get_me = AsyncMock(return_value=SimpleNamespace(username="bot"))
    factory = db.make_session_factory(db.get_engine("sqlite:///:memory:"))
    application = SimpleNamespace(
        bot_data={"session_factory": factory, "group_chat_id": 1},
        job_queue=MagicMock(),
        bot=bot,
    )

    await app._post_init(cast(Application, application))

    assert calls == ["rearm", "start", "reload"]
    assert isinstance(application.bot_data["reveal_cache"], RevealCache)


async def test_post_shutdown_stops_the_reveal_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = []
    monkeypatch.setattr(app, "stop_worker", stopped.append)
    application = app.build_application(_config())

    await app._post_shutdown(application)

    assert stopped == [application.bot_data]


@pytest.mark.parametrize("broken", ["start_worker", "reload_on_startup"])
async def test_post_init_survives_a_broken_reveal_setup(
    monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    """#295: a failing worker start or reload must not stop the bot from starting; every
    reveal then falls back to the photo."""

    def boom(*_args) -> None:
        raise OSError("can't spawn")

    async def aboom(*_args) -> None:
        raise OSError("db locked")

    monkeypatch.setattr(app, "rearm_pending_timeouts", AsyncMock())
    monkeypatch.setattr(app, "schedule_outbox_drain", lambda *_: None)
    monkeypatch.setattr(app, "schedule_period_job", lambda *_: None)
    menu = AsyncMock()
    monkeypatch.setattr(app, "refresh_command_menu", menu)
    monkeypatch.setattr(app, "start_worker", boom if broken == "start_worker" else lambda *_: None)
    monkeypatch.setattr(
        app.reveal, "reload_on_startup", aboom if broken == "reload_on_startup" else AsyncMock()
    )
    monkeypatch.setattr(app.settings, "get_language", lambda _session: "en")
    bot = MagicMock()
    bot.get_me = AsyncMock(return_value=SimpleNamespace(username="bot"))
    factory = db.make_session_factory(db.get_engine("sqlite:///:memory:"))
    application = SimpleNamespace(
        bot_data={"session_factory": factory, "group_chat_id": 1},
        job_queue=MagicMock(),
        bot=bot,
    )

    await app._post_init(cast(Application, application))

    bot.get_me.assert_awaited_once()
    menu.assert_awaited_once()
