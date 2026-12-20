"""Screenshot-source selection — the screenshot-less /newgame flow's own
sub-flow, reached from `search.py`'s `pick_callback_handler` once
identification is staged but no image exists yet. See MECHANICS.md's
"Starting a game" section.

Every screenshot-capable provider (Shikimori/Tenrai/TMDB) is always
offered, regardless of which provider did the identification: tapping
one the game already has an id for goes straight to its gallery
(same-provider path); tapping any other silently searches it by the
already-confirmed title and takes the top result (cross-provider
resolution, ticket 8) — with a "Wrong anime? Search again" button on
the resulting gallery for a correction, and the same correction is
reachable if the initial auto-search finds nothing at all.

Browsing an already-shown gallery (numbered picks, "More screenshots",
the "Wrong anime? Search again" correction sub-flow) lives in
screenshot_gallery.py instead — split out once this file's own total
complexity grew past qlty's threshold; that module imports the
`_fetch_screenshots_or_fallback`/`_provider_id`/`GalleryTarget`/
`_show_gallery_page` helpers below rather than duplicating them. The
source-button tap itself (searching, fetching, then committing what it
found before anything is sent) lives in source_pick.py for the same
reason."""

from dataclasses import dataclass
from typing import cast

from loguru import logger
from telegram import InputMediaPhoto, Update
from telegram.error import BadRequest, TelegramError, TimedOut
from telegram.ext import ContextTypes

from nani_pix_bot.commands.dm_start._shared import (
    IMAGE_DOWNLOAD_ERRORS,
    SEARCH_SERVICE_ERRORS,
    _reject_stale_tap,
    _stored_provider,
    client_for_source,
)
from nani_pix_bot.commands.dm_start.keyboards import (
    GalleryPage,
    screenshot_gallery_keyboard,
    screenshot_source_keyboard,
)
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.enums import Provider, SetupStep
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.search.shikimori import ShikimoriResult
from nani_pix_bot.services.search.tenrai import TenraiResult
from nani_pix_bot.services.search.tmdb import TMDBResult

GALLERY_PAGE_SIZE = 5
# Telegram downloads every URL in a gallery album before it answers, so the
# client's 5 s default read timeout is far too short (issue #283).
GALLERY_READ_TIMEOUT = 30

# The prompt for `stage_gallery_resume`'s one no-provider outcome: a stale
# "pick a different screenshot" tap on a game whose screenshot_source was
# cleared meanwhile. Unlike `dm_start.screenshot_source_picked` — which
# lands on a gallery message carrying its own buttons — this
# one has to be rendered *with* the source menu or the starter is left
# with nothing to tap. Placeholder-free, as SourceMenu.provider=None
# requires.
NO_SOURCE_PROMPT_KEY = "dm_start.pick_screenshot_source_prompt"


@dataclass(frozen=True)
class SourceMenu:
    """The source-selection menu, plus which provider is currently in
    play. Bundled into one object so the failure helpers below stay
    under qlty's parameter threshold (same reasoning as GalleryTarget
    above), and so `_screenshot_search_step` — which runs after its
    caller's session has closed and so can't look the game up itself —
    can be handed everything it needs to draw the menu in one value."""

    providers: list[Provider]
    # None only for the one failure with no provider to blame: a stale
    # "pick a different screenshot" button on a game whose
    # screenshot_source was cleared meanwhile. Nothing gets flagged and
    # the message carries no {service}.
    provider: Provider | None
    # Which game the menu is for — only so the log lines it leads to
    # can name it. None where a caller has no game to hand.
    game_id: int | None = None


@dataclass(frozen=True)
class ScreenshotFailure:
    """A screenshot-sub-flow failure, propagated up to whichever handler
    owns the reply: the message to show and the provider to blame. Every
    one of these ends at `reply_with_source_menu` — carrying the provider
    along means no caller has to remember which one it was asking about."""

    key: str
    provider: Provider


def _provider_id(game: Game, provider: Provider) -> int | None:
    """Typed wrapper around the getattr(game, provider.id_attr_name)
    dance used throughout this module — a bare getattr on a dynamic
    attribute name is `Any` to `ty`, which silently let a stale/cleared
    id (e.g. after clear_screenshot_selection) flow into a screenshot
    fetch as if it were always a real int. Routing every read through
    here means a caller has to explicitly deal with the `None` case."""
    return getattr(game, provider.id_attr_name)


async def _fetch_screenshots(provider: Provider, client, provider_id: int) -> list[str]:
    return await provider.screenshot_module.screenshots(client, provider_id)


async def _fetch_screenshots_or_fallback(
    context: ContextTypes.DEFAULT_TYPE, game_id: int, provider: Provider, provider_id: int | None
) -> list[str] | ScreenshotFailure:
    """Fetches `provider`'s screenshots for `provider_id` — the one
    chokepoint every screenshot-gallery call site routes through.
    Returns the url list on success (which can still legitimately be
    empty). On a stale/missing id, a fetch failure, or a genuinely empty
    result, returns the i18n key for a fallback message instead —
    distinguishing "couldn't reach the service" from "this one just has
    no screenshots" so the starter gets an accurate reason — which every
    caller hands to `reply_with_source_menu`.

    `setup_step` stays at PICKING_SCREENSHOT rather than moving to
    AWAITING_PHOTO_CHANGE: the starter is going back to the source menu,
    where typing a new query still has to route to the cross-provider
    search. Sending a plain photo works from here too — intake.py
    accepts one throughout PICKING_SCREENSHOT, which is what lets this
    step mean "which screen am I on" without also having to mean "may I
    accept a photo"."""
    if provider_id is None:
        logger.warning(
            "no {provider} id on file for a screenshot fetch (stale button?)",
            provider=provider,
            game_id=game_id,
        )
        return ScreenshotFailure("dm_start.no_screenshots_available", provider)

    client = client_for_source(context, provider)
    try:
        urls = await _fetch_screenshots(provider, client, provider_id)
    except SEARCH_SERVICE_ERRORS:
        logger.exception(
            "fetching {provider} screenshots failed for id {provider_id}",
            provider=provider,
            provider_id=provider_id,
            game_id=game_id,
        )
        return ScreenshotFailure("dm_start.screenshot_service_down", provider)

    if not urls:
        logger.info(
            "{provider} has no screenshots for id {provider_id}",
            provider=provider,
            provider_id=provider_id,
            game_id=game_id,
        )
        return ScreenshotFailure("dm_start.no_screenshots_available", provider)

    return urls


async def _search_provider(
    provider: Provider, client, query: str
) -> list[ShikimoriResult] | list[TenraiResult] | list[TMDBResult]:
    # `screenshot_module` itself already raises ValueError for
    # Provider.ANILIST (see its docstring in models/enums.py) — every
    # caller of this function only ever reaches it for a provider
    # already known to be screenshot-capable, so AniList can never
    # actually appear in the result. The cast states what is already
    # true rather than papering over a doubt (see _shared.py's
    # client_for_source for the same pattern): `screenshot_module`'s
    # declared return type has to cover all three screenshot-capable
    # providers at once, which is wider than what any one call site
    # here can ever get back.
    results = await provider.screenshot_module.search(client, query)
    return cast("list[ShikimoriResult] | list[TenraiResult] | list[TMDBResult]", results)


async def _get_provider_by_id(
    provider: Provider, client, external_id: int
) -> ShikimoriResult | TenraiResult | TMDBResult | None:
    # See _search_provider's comment above for why this cast is safe.
    result = await provider.screenshot_module.get_by_id(client, external_id)
    return cast("ShikimoriResult | TenraiResult | TMDBResult | None", result)


@dataclass(frozen=True)
class GalleryTarget:
    """Where a gallery page is being sent and which provider/offset
    it's paginating — bundled into one object so `_show_gallery_page`
    doesn't need a 6-argument signature (a qlty "many parameters"
    smell). `cross_provider` defaults to False since every caller in
    this ticket is same-provider; ticket 8 will pass True from its own
    cross-provider-resolution path."""

    chat_id: int
    provider: Provider
    offset: int
    cross_provider: bool = False


def source_menu_for(game: Game, provider: Provider | None) -> SourceMenu:
    return SourceMenu(
        providers=game_service.screenshot_capable_providers(game),
        provider=provider,
        game_id=game.id,
    )


@dataclass(frozen=True)
class FallbackNotice:
    """What send_fallback_notice needs, captured while the staging
    game's session was still open — see stage_fallback's docstring for
    why the send happens after that session closes."""

    menu: SourceMenu
    key: str


def stage_fallback(game: Game, fallback: ScreenshotFailure) -> FallbackNotice:
    """DB-phase half of showing `fallback` with the source menu — the
    caller commits this in its own session_scope block, then calls
    send_fallback_notice with the result once that block has closed:
    same "commit before send" reasoning as _shared.py's
    _stage_preview/_post_preview_album split, and post_current_image's
    (see jobs/timers/current_image.py's docstring) — a Telegram timeout
    on the notice must never roll back the re-arm below it.

    Puts the game back on PICKING_SCREENSHOT *and* points the picker at
    the provider being blamed, since that is literally the screen being
    shown — whatever step the failure interrupted (a gallery pick, a
    "More screenshots" page, the preview's "pick a different
    screenshot"), the starter is now looking at the source-selection
    menu again and a typed query has to route to the cross-provider
    search.

    The picker half matters most for a failure reached *from a
    same-provider gallery*: showing that gallery clears the picker
    (nothing is being resolved while it is up), so without re-arming it
    here a retyped query would be silently dropped by
    search_text_handler — the exact escape MECHANICS.md's "When a
    provider fails" promises. Setting it at this one chokepoint covers
    every provider-flagged failure screen uniformly, and can't
    resurrect the same-provider-gallery bug: this only ever runs when
    the source menu is *replacing* a gallery, never while one is up."""
    game.setup_step = SetupStep.PICKING_SCREENSHOT
    game.screenshot_picker_provider = fallback.provider
    return FallbackNotice(menu=source_menu_for(game, fallback.provider), key=fallback.key)


async def send_fallback_notice(send, notice: FallbackNotice, lang: str) -> None:
    await reply_with_source_menu(send, notice.menu, lang, notice.key)


async def reply_with_source_menu(send, menu: SourceMenu, lang: str, key: str) -> None:
    """The one exit every screenshot-sub-flow failure takes: say what
    went wrong, and put the starter back on the source-selection menu
    with the offending provider flagged.

    The screenshot sub-flow shipped without this (see MECHANICS.md's
    "Starting a game") and every failure reply went out with no buttons
    at all, leaving a SETUP game whose only escapes were `/stop` or the
    1-hour setup-abandon timer — a provider outage put the starter in a
    literal loop: type a query, get an error, repeat. This mirrors
    `_shared.py::_reply_service_down`, which has always done exactly
    this for the *identification* search, down to taking the `send`
    callable so one helper serves `query.edit_message_text`,
    `status_message.edit_text` and `context.bot.send_message` alike.

    Every fallback message names the provider, so `key` must be one of
    the `{service}` strings — except when there is no provider to blame
    (see SourceMenu.provider), where `key` must be a placeholder-free
    one, since i18n.t's `.format` raises on a missing kwarg."""
    logger.info(
        "back on the screenshot source menu with {key!r} (flagged: {flagged})",
        key=key,
        flagged=menu.provider,
        game_id=menu.game_id,
    )
    service = {"service": menu.provider.display_name} if menu.provider else {}
    await send(
        i18n.t(key, lang, **service),
        reply_markup=screenshot_source_keyboard(
            menu.providers, lang, failed_provider=menu.provider
        ),
    )


async def gallery_page_or_fallback(
    context: ContextTypes.DEFAULT_TYPE, target: GalleryTarget, urls: list[str], lang: str
) -> str | ScreenshotFailure:
    """`_show_gallery_page` for the callers whose own return value is
    "the i18n key for the message to edit the tapped message down to":
    the gallery's own confirmation once a page is up, or the page's
    ScreenshotFailure if Telegram wouldn't take it. Saves each of them repeating
    the same three-line None check around a call whose success value is
    always the same constant."""
    fallback = await _show_gallery_page(context, target, urls, lang)
    return fallback if fallback is not None else "dm_start.screenshot_source_picked"


@dataclass(frozen=True)
class ScreenshotPickerPrompt:
    """What send_screenshot_picker_prompt needs, captured while the
    staging game's session was still open — see stage_screenshot_picker's
    docstring for why the send happens after that session closes."""

    starter_id: int
    providers: list[Provider]


def stage_screenshot_picker(game: Game) -> ScreenshotPickerPrompt:
    """DB-phase half of the screenshot-source picker: moves the game to
    PICKING_SCREENSHOT. The caller commits this in its own session_scope
    block, then calls send_screenshot_picker_prompt with the result once
    that block has closed — same "commit before send" reasoning as
    _shared.py's _stage_preview/_post_preview_album split, and for the
    same reason (see jobs/timers/current_image.py's post_current_image
    docstring).

    Called from `search.py`'s `pick_callback_handler` (and `manual.py`'s
    synonym step) once identification is staged with no image yet. Every
    screenshot-capable provider is always offered (see
    game_service.screenshot_capable_providers) since cross-provider resolution means
    even an AniList/manual identification can still get a
    Shikimori/Tenrai/TMDB screenshot."""
    providers = game_service.screenshot_capable_providers(game)
    game.setup_step = SetupStep.PICKING_SCREENSHOT
    return ScreenshotPickerPrompt(starter_id=game.starter_id, providers=providers)


async def send_screenshot_picker_prompt(
    context: ContextTypes.DEFAULT_TYPE, prompt: ScreenshotPickerPrompt, lang: str
) -> None:
    await context.bot.send_message(
        chat_id=prompt.starter_id,
        text=i18n.t("dm_start.pick_screenshot_source_prompt", lang),
        reply_markup=screenshot_source_keyboard(prompt.providers, lang),
    )


def clear_screenshot_selection(game: Game) -> None:
    """Leaves the screenshot sub-flow behind: the picker stops resolving
    anything, and an API-picked screenshot plus the provider id that
    resolved it are dropped. Used by restart_identification below (a
    re-pick of the anime shouldn't leave the old anime's screenshot
    attached) and by intake.py, where a genuine upload supersedes
    whatever was staged before.

    Only an *image* clears the id: `screenshot_source` is None whenever
    nothing API-sourced backs `original_image`, which covers both a
    genuine upload and a picker that was merely pointed at a provider
    without ever picking from it. That second case is why this reads
    `screenshot_source` and not the picker column — the id it would
    otherwise null out is the identification id, deliberately kept so a
    later cross-search can reuse it (MECHANICS.md's "Starting a game")."""
    game.screenshot_picker_provider = None
    if game.screenshot_source is None:
        return
    # The column hands back a bare str, not a `Provider` (see
    # `_stored_provider`), so `.id_attr_name` needs the conversion first
    # — a plain str has no such attribute.
    setattr(game, _stored_provider(game.screenshot_source).id_attr_name, None)
    game.original_image = None
    game.shown_screenshot_urls = None
    game.screenshot_source = None


def restart_identification(game: Game) -> None:
    """Back to picking a method, the anime forgotten: an API-picked
    screenshot of it goes too (an upload stays), and so does everything
    identified about it, so a background lookup still in flight for it is
    discarded as stale — the author's clue screenshots and their mode
    included (clear_identification). The preview's "Re-search title" and
    the "Pick a different anime" button (#429) on every later setup
    screen."""
    clear_screenshot_selection(game)
    game_service.clear_identification(game)
    game.setup_step = SetupStep.PICKING_METHOD


@dataclass(frozen=True)
class GalleryResume:
    """What send_gallery_resume needs, captured while the game's session was
    still open — see stage_gallery_resume for why the fetch and the send
    wait until it has closed."""

    game_id: int
    starter_id: int
    provider: Provider
    provider_id: int | None


def stage_gallery_resume(game: Game) -> GalleryResume | None:
    """DB-phase half of re-showing `game.screenshot_source`'s gallery from the
    top — preview.py's "Change image" -> "Pick a different screenshot"
    branch, reached only when the current image is API-sourced (ticket 9).
    Moves the game to PICKING_SCREENSHOT and arms the picker. The caller
    commits that, then calls send_gallery_resume once its session has
    closed (issue #156), so neither the provider round-trip nor the
    gallery send can roll this back — the same "commit before send"
    split as stage_fallback/send_fallback_notice.

    None for a stale button (`screenshot_source` cleared by a "Re-search
    title" since this preview message was sent): the caller re-offers the
    plain source menu, since there is no gallery to carry buttons."""
    game.setup_step = SetupStep.PICKING_SCREENSHOT
    stored = game.screenshot_source
    if stored is None:
        logger.warning("gallery resume with no screenshot_source (stale button)", game_id=game.id)
        return None
    # The column hands back a bare str, so this is the one place in this
    # module that has to say so — see `_stored_provider`.
    provider = _stored_provider(stored)
    # The gallery is drawn cross_provider=True, so it carries "Wrong anime?
    # Search again" — which means a typed correction has to route to
    # _screenshot_search_step, which is what the picker column is for.
    game.screenshot_picker_provider = provider
    return GalleryResume(game.id, game.starter_id, provider, _provider_id(game, provider))


async def send_gallery_resume(
    context: ContextTypes.DEFAULT_TYPE, resume: GalleryResume, lang: str
) -> str | ScreenshotFailure:
    """Network-phase half: fetches the gallery and shows its first page.
    `cross_provider=True` unconditionally so "Wrong anime? Search again" is
    always offered here, letting the starter back out to a different
    provider entirely if nothing in this one's gallery fits. Returns the
    i18n key for the caller's own follow-up message edit, or the
    ScreenshotFailure the caller stages and shows with the source menu."""
    result = await _fetch_screenshots_or_fallback(
        context, resume.game_id, resume.provider, resume.provider_id
    )
    if isinstance(result, ScreenshotFailure):
        return result
    target = GalleryTarget(
        chat_id=resume.starter_id, provider=resume.provider, offset=0, cross_provider=True
    )
    return await gallery_page_or_fallback(context, target, result, lang)


async def screenshot_upload_instead_callback_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """ "Upload my own instead" — offered on both the source-selection
    keyboard and the gallery keyboard, but registered as its own
    handler (rather than duplicated in each of theirs) since the
    behavior is identical regardless of which screen it was tapped
    from: fall back to the traditional upload flow, reusing the
    existing "Change image" photo-replacement handling."""
    query = update.callback_query
    if query is None:
        return
    user = query.from_user
    if user is None:
        return

    session_factory = context.bot_data["session_factory"]
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        game = game_service.get_setup_game_for_starter(session, user.id)
        if game is None:
            await _reject_stale_tap(query, lang)
            return
        # Acknowledged here rather than above the lookup: a query id can
        # only be answered once, and the stale branch needs that answer
        # to carry its alert (see _reject_stale_tap).
        await query.answer()
        logger.info('tapped "Upload my own instead"', game_id=game.id)
        game.setup_step = SetupStep.AWAITING_PHOTO_CHANGE
    # After the commit: the prompt may land even if the edit times out.
    await query.edit_message_text(i18n.t("dm_start.ask_new_photo", lang))


async def _show_gallery_page(
    context: ContextTypes.DEFAULT_TYPE, target: GalleryTarget, urls: list[str], lang: str
) -> ScreenshotFailure | None:
    """Sends an album of up to GALLERY_PAGE_SIZE numbered screenshots
    starting at `target.offset`, followed by the gallery's own buttons
    message. Telegram fetches media-group photos server-side from a URL
    directly, so normally nothing is downloaded until one is picked.

    Handing those URLs to Telegram is also what makes this the one place
    a *Telegram* error can mean "this provider is unreachable": if it
    can't fetch one (hotlink blocking, still over 10MB, a dead CDN path)
    it answers with a BadRequest, which used to escape every caller and
    reach app._error_handler with no reply going out at all. Since
    issue #283 that first gets a retry with bytes we download ourselves
    (_deliver_album); only when that fails too does this return a
    ScreenshotFailure, taking the same source-menu exit as the provider
    timing out — every caller already had to handle one."""
    shown = urls[target.offset : target.offset + GALLERY_PAGE_SIZE]
    if not shown:
        # Defensive only: every caller either passes offset 0 against a
        # list _fetch_screenshots_or_fallback already guaranteed is
        # non-empty, or (paging) checks the slice itself and falls back
        # to the source menu. It used to be the paging path's actual
        # landing spot, on the since-disproved reasoning that "the
        # gallery message that button came from is still on screen with
        # all its own buttons" — it is not: the caller edits that very
        # message, so this notice went out bare *and* took the only
        # keyboard with it. A bare notice is safe only because nothing
        # reaches it; anything that starts to must fall back instead.
        logger.warning(
            "{provider} gallery page at offset {offset} is past the end of {count} url(s)",
            provider=target.provider,
            offset=target.offset,
            count=len(urls),
        )
        await context.bot.send_message(
            chat_id=target.chat_id,
            text=i18n.t(
                "dm_start.no_screenshots_available",
                lang,
                service=target.provider.display_name,
            ),
        )
        return None

    if not await _deliver_album(context, target, shown):
        return ScreenshotFailure("dm_start.screenshot_service_down", target.provider)
    has_more = len(urls) > target.offset + len(shown)
    page = GalleryPage(
        provider=target.provider,
        offset=target.offset,
        count=len(shown),
        has_more=has_more,
        cross_provider=target.cross_provider,
        # None on the first page — nothing to go back to. Clamped rather
        # than allowed negative, so a gallery reached at an odd offset
        # (a stale button) still steps back to a valid page.
        previous_offset=max(target.offset - GALLERY_PAGE_SIZE, 0) if target.offset else None,
    )
    # An album that lands without its buttons message is a gallery nobody
    # can pick from, which is the same dead end by a different route.
    try:
        await context.bot.send_message(
            chat_id=target.chat_id,
            text=i18n.t("dm_start.pick_screenshot_prompt", lang),
            reply_markup=screenshot_gallery_keyboard(page, lang),
        )
    except TelegramError:
        logger.exception(
            "couldn't send the {provider} gallery's buttons at offset {offset}",
            provider=target.provider,
            offset=target.offset,
        )
        return ScreenshotFailure("dm_start.screenshot_service_down", target.provider)
    return None


def _numbered(target: GalleryTarget, index: int) -> str:
    return str(target.offset + index + 1)


async def _deliver_album(
    context: ContextTypes.DEFAULT_TYPE, target: GalleryTarget, shown: list[str]
) -> bool:
    """Deliver the page, uploading bytes when Shikimori uses a dedicated proxy.

    Other galleries send URLs for Telegram to fetch.
    A timeout is not a refusal: Telegram fetches every URL before it
    answers, so the album most likely arrived. A refused fetch
    (webpage_curl_failed and the like: hotlink blocking, a slow or dead
    CDN path) gets one retry with bytes downloaded ourselves. False only
    when the page couldn't be shown at all."""
    if target.provider is Provider.SHIKIMORI and "shikimori_client" in context.bot_data:
        return await _upload_page(context, target, shown)
    media = [
        InputMediaPhoto(media=url, caption=_numbered(target, i)) for i, url in enumerate(shown)
    ]
    fields = {"provider": target.provider, "offset": target.offset, "count": len(shown)}
    try:
        await context.bot.send_media_group(
            chat_id=target.chat_id, media=media, read_timeout=GALLERY_READ_TIMEOUT
        )
    except TimedOut:
        logger.warning(
            "the {provider} gallery page at offset {offset} ({count} screenshot(s)) timed out"
            " — it most likely arrived, sending its buttons anyway",
            **fields,
        )
    except BadRequest as exc:
        if not await _upload_page(context, target, shown, fetch_error=str(exc)):
            return False
    except TelegramError:
        logger.exception(
            "Telegram refused the {provider} gallery page at offset {offset}"
            " ({count} screenshot(s))",
            **fields,
        )
        return False
    return True


async def _download_page(
    context: ContextTypes.DEFAULT_TYPE, target: GalleryTarget, shown: list[str]
) -> list[InputMediaPhoto]:
    client = client_for_source(context, target.provider)
    media = []
    for i, url in enumerate(shown):
        try:
            response = await client.get(url)
            response.raise_for_status()
        except IMAGE_DOWNLOAD_ERRORS as exc:
            logger.warning(
                "couldn't download {provider} screenshot #{number} for the gallery: {error}",
                provider=target.provider,
                number=_numbered(target, i),
                error=exc,
            )
            continue
        media.append(InputMediaPhoto(media=response.content, caption=_numbered(target, i)))
    return media


async def _upload_page(
    context: ContextTypes.DEFAULT_TYPE,
    target: GalleryTarget,
    shown: list[str],
    *,
    fetch_error: str | None = None,
) -> bool:
    fields = {"provider": target.provider, "offset": target.offset, "count": len(shown)}
    media = await _download_page(context, target, shown)
    try:
        if len(media) == 1:  # an album needs at least two
            only = media[0]
            await context.bot.send_photo(
                chat_id=target.chat_id, photo=only.media, caption=only.caption
            )
        elif media:
            await context.bot.send_media_group(chat_id=target.chat_id, media=media)
    except TelegramError:
        logger.exception(
            "couldn't upload the {provider} gallery page at offset {offset}"
            " ({count} screenshot(s))",
            **fields,
        )
        return False
    if not media:
        logger.error(
            "couldn't download any {provider} screenshots for the gallery page at offset {offset}"
            " ({count} screenshot(s))",
            **fields,
        )
        return False
    if fetch_error is not None:
        logger.warning(
            "Telegram couldn't fetch the {provider} gallery page at offset {offset}: {error}"
            " — re-sent {sent} of {count} screenshot(s) as uploads",
            error=fetch_error,
            sent=len(media),
            **fields,
        )
    return True
