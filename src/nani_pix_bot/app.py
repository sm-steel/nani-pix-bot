"""Application entry point: wires the python-telegram-bot Application,
registers command handlers, and re-arms any pending 2-day timeout
JobQueue jobs from the database on startup (JobQueue jobs don't survive
a process restart — see MECHANICS.md's "Timeout" section)."""

import re
from collections.abc import Mapping
from typing import Any

import httpx
from cryptography.fernet import Fernet
from loguru import logger
from telegram import Update
from telegram.error import BadRequest, Conflict, NetworkError, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    JobQueue,
    MessageHandler,
    TypeHandler,
    filters,
)

from nani_pix_bot import db, heartbeat
from nani_pix_bot.commands import (
    achievements,
    balance,
    candles,
    cosmetics,
    currency_config,
    dm_start,
    game_flow,
    gamesenabled,
    gifts,
    grant_item,
    grant_item_picker,
    hexes,
    history,
    inventory,
    language,
    leaderboard,
    mal_link,
    newyear_archive,
    omikuji,
    onboarding,
    partialmatch,
    profile,
    quiet_hours,
    refund,
    refund_picker,
    season,
    season_pass,
    season_shop,
    setautostart,
    setwinner,
    setwinner_picker,
    shop,
    social,
    stageconfig,
    standings,
    standings_dm,
    status,
    tip,
    title,
    trophies,
    version,
)
from nani_pix_bot.commands.achievements import browser as achievements_browser
from nani_pix_bot.commands.achievements import someone_else_picker as achievements_someone_else
from nani_pix_bot.commands.dm_start.keyboards import (
    SCREENSHOT_UPLOAD_CALLBACK_DATA,
    SEARCH_RETRY_CALLBACK_DATA,
)
from nani_pix_bot.commands.helpers import log_scope, paging, player_tracking
from nani_pix_bot.commands.helpers.bot_menu import refresh_command_menu
from nani_pix_bot.commands.helpers.mal_config import MAL_BOT_DATA_KEYS
from nani_pix_bot.commands.language import SET_LANGUAGE_PREFIX
from nani_pix_bot.commands.profile import browse as profile_browse
from nani_pix_bot.commands.profile import someone_else_picker as profile_someone_else
from nani_pix_bot.commands.profile.data import PREFIX as PROFILE_PREFIX
from nani_pix_bot.commands.quiet_hours import SET_TIMEZONE_PREFIX
from nani_pix_bot.commands.rooms import install as install_rooms
from nani_pix_bot.commands.rooms import personal as personal_rooms
from nani_pix_bot.commands.rooms import shared as shared_clubroom
from nani_pix_bot.config import Config, load_config
from nani_pix_bot.jobs import reveal, reveal_pregen
from nani_pix_bot.jobs.announcements import schedule_outbox_drain
from nani_pix_bot.jobs.periods import schedule_period_job
from nani_pix_bot.jobs.reveal import RevealCache, start_worker, stop_worker
from nani_pix_bot.jobs.seasons import schedule_season_job
from nani_pix_bot.jobs.timers import rearm_pending_timeouts
from nani_pix_bot.logging_config import setup_logging
from nani_pix_bot.models.enums import Provider
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import ny27_reward_events, settings
from nani_pix_bot.services.ny27_social import progress as social_progress
from nani_pix_bot.services.ny27_social.catalogue import RUN_ID as NEW_YEAR_RUN_ID
from nani_pix_bot.services.seasons import dispatch, story_store
from nani_pix_bot.services.version import installed_version

# python-telegram-bot's ApplicationBuilder defaults this to 1 (general
# Bot-API requests default to 256) — a single connection that fails
# mid-handshake instead of cleanly erroring can wedge it permanently,
# silently killing all future polling (see the 2026-09-13 incident,
# issue #51). This doesn't fix that underlying httpx/httpcore behavior,
# it just means one stuck connection is no longer enough to wedge
# everything — see heartbeat.py + docker-compose.yml's healthcheck for
# the actual detection/recovery.
GET_UPDATES_CONNECTION_POOL_SIZE = 4

# Everything else registers into PTB's default group (0). Named rather
# than literal so tests can assert "before the commands" instead of
# hard-coding -1 in two places.
_LOG_SCOPE_GROUP = -2
_PLAYER_TRACKING_GROUP = -1

# Which identification-search pick prefixes route to
# pick_callback_handler. Built from Provider.pick_prefix rather than typed
# out as four literals: this pattern decides which handler even *sees* an
# update, so a fifth provider added to the enum and to keyboards.py but
# forgotten here would produce buttons whose taps silently reach nothing
# at all. See keyboards.py's `<provider>_pick:` prefixes (also read off
# Provider.pick_prefix), which this has to keep matching.
_PICK_PREFIX_PATTERN = "|".join(re.escape(provider.pick_prefix) for provider in Provider)


def _usable_mal_encryption_key(key: str | None) -> str | None:
    """`key` if this bot can actually encrypt with it, None if it isn't a
    well-formed Fernet key at all.

    Constructing the `Fernet` once here is the only place that happens
    before a player's tokens are written: services/security/token_crypto.py
    builds one lazily inside encrypt()/decrypt(), so a malformed key used
    to surface for the first time on a real link attempt — after the
    player had already spent their single-use MAL authorization code.
    Rejecting it here instead hides the "My MAL List" button and makes
    /linkmal say it isn't configured (see
    commands/helpers/mal_config.py), which is the honest answer: a bot
    that cannot store tokens cannot link accounts. Never log the key
    itself — this repo is public, and so is the deploy logs' audience."""
    if key is None:
        return None
    try:
        Fernet(key.encode())
    except ValueError:
        logger.error(
            "MAL_TOKEN_ENCRYPTION_KEY is not a valid Fernet key (44 url-safe-base64 "
            "characters, e.g. from Fernet.generate_key()) — MAL account linking is "
            "disabled until it is fixed (see .env.example)"
        )
        return None
    return key


def _warn_about_partial_mal_config(bot_data: Mapping[str, Any]) -> None:
    """The four MAL settings are optional *together* — a fresh clone with
    none of them simply never offers the "My MAL List" method. Some but
    not all is the dangerous shape, and nothing downstream can recover
    from it, so it gets said out loud at boot rather than showing up as a
    method that can't finish (same precedent as the TMDB warning in
    build_application). Each `bot_data` key is its env var lowercased, so
    the names below need no second hardcoded list."""
    missing = [key.upper() for key in MAL_BOT_DATA_KEYS if not bot_data.get(key)]
    if not missing or len(missing) == len(MAL_BOT_DATA_KEYS):
        return
    logger.warning(
        "MAL account linking is only partly configured — {missing} missing or unusable, so "
        'the "My MAL List" identification method stays hidden and /linkmal will say '
        "it isn't configured (see .env.example)",
        missing=", ".join(missing),
    )


def _run_jobs_however_late(job_queue: JobQueue | None) -> None:
    """Every job is armed in _post_init — before PTB starts the JobQueue's
    scheduler, which only happens in Application.start(), after get_me, the
    command-menu refresh and start_polling — and rearm_pending_timeouts arms
    an overdue deadline at 0. APScheduler's default misfire grace is 1 s:
    anything already more than that overdue when the scheduler first looks
    is logged as "missed" and dropped, and a one-shot job is never re-armed
    until the next restart. Issue #336: the 1.14.1 deploy took 1.46 s and
    lost the period job for the process's life. So run every job however
    late it is — each callback re-reads the DB and no-ops on an already-
    resolved game/turn/period, so late is always better than never.
    PTB's documented way to add a scheduler setting is to re-pass its own
    configuration alongside it."""
    if job_queue is None:
        return
    job_queue.scheduler.configure(
        **job_queue.scheduler_configuration, job_defaults={"misfire_grace_time": None}
    )


def build_application(config: Config) -> Application:
    dispatch.register(NEW_YEAR_RUN_ID, social_progress.on_season_event)
    dispatch.register(NEW_YEAR_RUN_ID, ny27_reward_events.on_event)
    builder = ApplicationBuilder().token(config.bot_token)
    builder = builder.get_updates_connection_pool_size(GET_UPDATES_CONNECTION_POOL_SIZE)
    if config.telegram_proxy_url:
        builder = builder.proxy(config.telegram_proxy_url).get_updates_proxy(
            config.telegram_proxy_url
        )
    application = builder.post_init(_post_init).post_shutdown(_post_shutdown).build()
    _run_jobs_however_late(application.job_queue)

    engine = db.get_engine(config.database_url)
    application.bot_data["session_factory"] = db.make_session_factory(engine)
    if registry.get(NEW_YEAR_RUN_ID) is not None:
        story_store.register()
    # Shared by anilist.py/shikimori.py — a plain HTTP client, nothing
    # service-specific about it (each module sends its own headers per
    # request). Both are reachable directly, no proxy needed.
    application.bot_data["search_client"] = httpx.AsyncClient(timeout=30)
    if not config.tmdb_read_access_token:
        # Optional by design (config.py) — but without this, a fresh
        # clone offers a TMDB identification method whose every call
        # 401s and reads to the starter as "the service is down", with
        # nothing anywhere saying why. Never log the token itself: this
        # repo is public and so are the deploy logs' audience.
        logger.warning(
            "TMDB_READ_ACCESS_TOKEN is not set — TMDB search and screenshots will "
            "fail as if the service were down until it is configured (see .env.example)"
        )
    # tmdb.py needs its own client: TMDB may be blocked/unreachable on
    # some hosts (reachable via the same optional proxy Telegram already
    # uses, if configured — see ARCHITECTURE.md's connectivity section)
    # and needs a Bearer-token Authorization header on every request, set
    # here as a client default so tmdb.py itself never has to touch the
    # secret.
    application.bot_data["tmdb_client"] = httpx.AsyncClient(
        timeout=30,
        proxy=config.telegram_proxy_url,
        headers=(
            {"Authorization": f"Bearer {config.tmdb_read_access_token}"}
            if config.tmdb_read_access_token
            else {}
        ),
    )
    # tenrai.py gets its own client too, same as tmdb.py's above — may
    # need the same optional proxy, but no auth header: Tenrai's public
    # tier needs none (see services/search/tenrai.py's module docstring).
    application.bot_data["tenrai_client"] = httpx.AsyncClient(
        timeout=30, proxy=config.telegram_proxy_url
    )
    # MAL's official API (myanimelist.net/api.myanimelist.net) — unlike
    # tmdb_client, this can't preset a static Authorization default
    # header, since every player has their own Bearer token; callers
    # (services/search/mal_user.py) pass it per request instead.
    application.bot_data["mal_client"] = httpx.AsyncClient(
        timeout=30, proxy=config.telegram_proxy_url
    )
    # Pulled out of `config` individually, matching how group_chat_id/
    # game_topic_id are already exposed to handlers above — this
    # codebase never stores the whole Config object in bot_data.
    application.bot_data["mal_client_id"] = config.mal_client_id
    application.bot_data["mal_client_secret"] = config.mal_client_secret
    application.bot_data["mal_redirect_uri"] = config.mal_redirect_uri
    application.bot_data["mal_token_encryption_key"] = _usable_mal_encryption_key(
        config.mal_token_encryption_key
    )
    _warn_about_partial_mal_config(application.bot_data)
    application.bot_data["group_chat_id"] = config.group_chat_id
    application.bot_data["game_topic_id"] = config.game_topic_id

    # Earliest of all: every update starts with a fresh structured log
    # context (issue #230), so even remember_user's lines carry its user.
    application.add_handler(TypeHandler(Update, log_scope.bind_update), group=_LOG_SCOPE_GROUP)

    # Outside the default group too. -1 runs it before every
    # command handler below (PTB walks groups in order and carries on to
    # the next one unless a callback raises ApplicationHandlerStop, which
    # this one never does), so a user is recorded from the very update
    # that first mentions them — including the /correct that needs them.
    application.add_handler(
        TypeHandler(Update, player_tracking.remember_user), group=_PLAYER_TRACKING_GROUP
    )

    application.add_handler(
        MessageHandler(filters.PHOTO & filters.ChatType.PRIVATE, dm_start.photo_handler)
    )
    application.add_handler(CommandHandler("newgame", dm_start.newgame_command))
    application.add_handler(
        MessageHandler(
            filters.TEXT & filters.ChatType.PRIVATE & ~filters.COMMAND,
            dm_start.search_text_handler,
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.pick_callback_handler,
            pattern=rf"^({re.escape(SEARCH_RETRY_CALLBACK_DATA)}|{_PICK_PREFIX_PATTERN})",
        )
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.method_pick_callback_handler, pattern=r"^method:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.repick_callback_handler, pattern=r"^repick:")
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.screenshot_upload_instead_callback_handler,
            pattern=rf"^{re.escape(SCREENSHOT_UPLOAD_CALLBACK_DATA)}$",
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.screenshot_source_callback_handler, pattern=r"^screenshot_source:"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.screenshot_gallery_callback_handler,
            pattern=r"^(screenshot_pick:|screenshot_more:)",
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.screenshot_search_again_callback_handler,
            pattern=r"^screenshot_search_again:",
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dm_start.screenshot_search_pick_callback_handler,
            pattern=r"^screenshot_search_pick:",
        )
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.mal_list_page_callback_handler, pattern=r"^mal_list_page:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.mal_list_pick_callback_handler, pattern=r"^mal_list_pick:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.preview_callback_handler, pattern=r"^preview:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.clue_panel_callback_handler, pattern=r"^cluepanel:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.clue_gallery_callback_handler, pattern=r"^cluegal:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.numbers_callback_handler, pattern=r"^numbers:")
    )
    application.add_handler(
        CallbackQueryHandler(dm_start.aliases_callback_handler, pattern=r"^aliases:")
    )
    application.add_handler(
        CallbackQueryHandler(
            language.language_callback_handler, pattern=rf"^{re.escape(SET_LANGUAGE_PREFIX)}"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            quiet_hours.timezone_callback_handler, pattern=rf"^{re.escape(SET_TIMEZONE_PREFIX)}"
        )
    )
    application.add_handler(
        CallbackQueryHandler(game_flow.stop_callback_handler, pattern=r"^stop:")
    )
    application.add_handler(
        CallbackQueryHandler(game_flow.vote_callback_handler, pattern=r"^vote:")
    )
    application.add_handler(
        CallbackQueryHandler(refund.refund_callback_handler, pattern=r"^refund:")
    )
    application.add_handler(CallbackQueryHandler(shop.shop_callback_handler, pattern=r"^shop:"))
    application.add_handler(CallbackQueryHandler(title.title_callback, pattern=r"^title:"))
    application.add_handler(
        CallbackQueryHandler(cosmetics.cosmetics_callback, pattern=rf"^{cosmetics.PREFIX}")
    )
    application.add_handler(
        CallbackQueryHandler(season_pass.season_pass_callback, pattern=rf"^{season_pass.PREFIX}")
    )
    application.add_handler(
        CallbackQueryHandler(season_shop.season_shop_callback, pattern=rf"^{season_shop.PREFIX}")
    )
    application.add_handler(
        CallbackQueryHandler(achievements_browser.achievements_callback, pattern=r"^ach:")
    )
    application.add_handler(
        CallbackQueryHandler(hexes.hex_callback, pattern=rf"^{re.escape(hexes.PREFIX)}")
    )
    application.add_handler(
        CallbackQueryHandler(tip.tip_callback, pattern=rf"^{re.escape(tip.PREFIX)}")
    )
    application.add_handler(
        CallbackQueryHandler(
            game_flow.correct_callback, pattern=rf"^{re.escape(game_flow.CORRECT_PREFIX)}"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            game_flow.skip_callback, pattern=rf"^{re.escape(game_flow.SKIP_PREFIX)}"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            setwinner_picker.setwinner_callback,
            pattern=rf"^{re.escape(setwinner_picker.PREFIX)}",
        )
    )
    application.add_handler(
        CallbackQueryHandler(profile_browse.profile_callback, pattern=rf"^{PROFILE_PREFIX}")
    )
    for picker_callback, prefix in (
        (refund_picker.refund_picker_callback, refund_picker.PREFIX),
        (grant_item_picker.grant_item_callback, grant_item_picker.PREFIX),
        (
            profile_someone_else.profile_someone_else_callback,
            profile_someone_else.SOMEONE_ELSE.spec.prefix,
        ),
        (
            achievements_someone_else.achievements_someone_else_callback,
            achievements_someone_else.SOMEONE_ELSE.spec.prefix,
        ),
    ):
        application.add_handler(
            CallbackQueryHandler(picker_callback, pattern=rf"^{re.escape(prefix)}")
        )
    application.add_handler(CallbackQueryHandler(standings_dm.standings_callback, pattern=r"^std:"))
    application.add_handler(CallbackQueryHandler(leaderboard.leaderboard_callback, pattern=r"^lb:"))
    application.add_handler(CallbackQueryHandler(history.history_callback, pattern=r"^hist:"))
    application.add_handler(CallbackQueryHandler(version.version_callback, pattern=r"^ver:"))
    application.add_handler(
        CallbackQueryHandler(paging.noop_callback, pattern=rf"^{re.escape(paging.NOOP)}$")
    )
    application.add_handler(
        CallbackQueryHandler(game_flow.sharpen_callback_handler, pattern=r"^sharpen:")
    )
    application.add_handler(CommandHandler("guess", game_flow.guess_command))
    application.add_handler(CommandHandler("bounty", game_flow.bounty_command))
    application.add_handler(CommandHandler("sharpen", game_flow.sharpen_command))
    application.add_handler(CommandHandler("correct", game_flow.correct_command))
    application.add_handler(CommandHandler("skip", game_flow.skip_command))
    application.add_handler(CommandHandler("pass", game_flow.pass_command))
    application.add_handler(CommandHandler("stop", game_flow.stop_command))
    application.add_handler(CommandHandler("leaderboard", leaderboard.leaderboard_command))
    application.add_handler(CommandHandler("status", status.status_command))
    application.add_handler(CommandHandler("balance", balance.balance_command))
    application.add_handler(CommandHandler("inventory", inventory.inventory_command))
    application.add_handler(CommandHandler("profile", profile.profile_command))
    if install_rooms(application):
        application.add_handler(CommandHandler("room", personal_rooms.room_command))
        application.add_handler(CommandHandler("clubroom", shared_clubroom.clubroom_command))
    application.add_handler(CommandHandler(["companions", "friends"], social.social_command))
    application.add_handler(CallbackQueryHandler(social.callback, pattern=rf"^{social.PREFIX}"))
    application.add_handler(CommandHandler("gifts", gifts.gifts_command))
    application.add_handler(CommandHandler("trophies", trophies.trophies_command))
    application.add_handler(CallbackQueryHandler(gifts.gifts_callback, pattern=rf"^{gifts.PREFIX}"))
    application.add_handler(
        CallbackQueryHandler(trophies.trophies_callback, pattern=rf"^{trophies.PREFIX}")
    )
    application.add_handler(CommandHandler("shop", shop.shop_command))
    application.add_handler(CommandHandler("seasonpass", season_pass.season_pass_command))
    application.add_handler(CommandHandler("seasonshop", season_shop.season_shop_command))
    application.add_handler(CommandHandler("marathon", newyear_archive.marathon_command))
    application.add_handler(CommandHandler("album", newyear_archive.album_command))
    application.add_handler(
        CallbackQueryHandler(
            newyear_archive.archive_callback, pattern=rf"^{newyear_archive.PREFIX}"
        )
    )
    application.add_handler(CommandHandler("tip", tip.tip_command))
    application.add_handler(CommandHandler("hex", hexes.hex_command))
    application.add_handler(CommandHandler("hexes", hexes.hexes_command))
    application.add_handler(CommandHandler("omikuji", omikuji.omikuji_command))
    application.add_handler(CommandHandler("pixelconfig", currency_config.currency_config_command))
    application.add_handler(CommandHandler("partialmatch", partialmatch.partialmatch_command))
    application.add_handler(CommandHandler("refund", refund.refund_command))
    application.add_handler(CommandHandler("title", title.title_command))
    application.add_handler(CommandHandler("cosmetics", cosmetics.cosmetics_command))
    application.add_handler(CommandHandler("setwinner", setwinner.setwinner_command))
    application.add_handler(CommandHandler("language", language.language_command))
    application.add_handler(CommandHandler("linkmal", mal_link.linkmal_command))
    application.add_handler(CommandHandler("unlinkmal", mal_link.unlinkmal_command))
    application.add_handler(CommandHandler("start", onboarding.start_command))
    application.add_handler(CommandHandler("help", onboarding.help_command))
    application.add_handler(CommandHandler("stageconfig", stageconfig.stageconfig_command))
    application.add_handler(CommandHandler("setstageconfig", stageconfig.setstageconfig_command))
    application.add_handler(CommandHandler("setstage", stageconfig.setstage_command))
    application.add_handler(CommandHandler("setgamesenabled", gamesenabled.setgamesenabled_command))
    application.add_handler(CommandHandler("setautostart", setautostart.setautostart_command))
    application.add_handler(CommandHandler("timezone", quiet_hours.timezone_command))
    application.add_handler(CommandHandler("quiethours", quiet_hours.quiethours_command))
    application.add_handler(CommandHandler("season", season.season_command))
    application.add_handler(CommandHandler("grantitem", grant_item.grant_item_command))
    application.add_handler(CommandHandler("version", version.version_command))
    application.add_handler(CommandHandler("achievements", achievements.achievements_command))
    application.add_handler(CommandHandler("standings", standings.standings_command))
    application.add_handler(CommandHandler("candles", candles.candles_command))
    application.add_handler(CommandHandler("history", history.history_command))
    application.add_error_handler(_error_handler)

    return application


async def _error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log recoverable polling and transport failures and trace unhandled errors."""
    error = context.error
    if isinstance(error, Conflict):
        logger.warning("Telegram polling conflict: {error}", error=error)
        return
    if isinstance(error, NetworkError) and not isinstance(error, BadRequest):
        logger.warning("network error talking to Telegram: {error}", error=error)
        return
    if isinstance(error, TelegramError):
        logger.opt(exception=error).error("Telegram error: {error}", error=error)
        return
    logger.opt(exception=error).error(
        "unhandled exception while processing update: {update}", update=update
    )


async def _start_reveal(application: Application) -> None:
    """Never lets the reveal feature stop the bot from starting: on any failure the bot runs
    without a worker, and every reveal then falls back to the plain photo."""
    try:
        application.bot_data["reveal_cache"] = RevealCache()
        start_worker(application.bot_data)
        await reveal.reload_on_startup(application)
    except Exception:
        logger.opt(exception=True).error(
            "the animated reveal couldn't start; reveals will post the plain photo"
        )


async def _post_init(application: Application) -> None:
    session_factory = application.bot_data["session_factory"]
    await rearm_pending_timeouts(application.job_queue, session_factory)
    # The reveal worker (#295) before the reload: reloading may re-render a
    # pending slot through it. start_worker also warms the worker up.
    await _start_reveal(application)
    schedule_outbox_drain(application.job_queue)
    schedule_period_job(application.job_queue, 0)
    schedule_season_job(application.job_queue, 0)

    me = await application.bot.get_me()
    application.bot_data["bot_username"] = me.username
    logger.info("logged in as @{bot_username}", bot_username=me.username)

    with db.session_scope(session_factory) as session:
        lang = settings.get_language(session)
    await refresh_command_menu(
        application.bot, group_chat_id=application.bot_data["group_chat_id"], lang=lang
    )


async def _post_shutdown(application: Application) -> None:
    """The four `httpx.AsyncClient`s built in build_application() are
    ours, not PTB's, so nothing else closes them. In production they're
    process-lifetime objects and this is just tidiness on the way out;
    in tests, where an Application is built per case, it's what stops
    four clients leaking every time. Also cancels the reveal's startup re-renders,
    then stops the reveal worker process (#295) without waiting for an in-flight render."""
    await reveal_pregen.cancel_startup_tasks()
    stop_worker(application.bot_data)
    for key in ("search_client", "tmdb_client", "tenrai_client", "mal_client"):
        client = application.bot_data.get(key)
        if client is not None:
            await client.aclose()
    logger.debug("closed the search HTTP clients")


def main() -> None:
    config = load_config()
    setup_logging(
        config.log_level,
        config.secret_values(),
        fmt=config.log_format,
        static={
            "service": "nani-pix-bot",
            "version": installed_version(),
            "group_chat_id": config.group_chat_id,
            "game_topic_id": config.game_topic_id,
        },
    )
    application = build_application(config)
    heartbeat.install(application)
    application.run_polling()


if __name__ == "__main__":
    main()
