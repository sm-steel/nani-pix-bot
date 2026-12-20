from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Message, Update
from telegram.constants import ChatMemberStatus, ChatType
from telegram.ext import CallbackContext, CallbackQueryHandler, CommandHandler, ContextTypes

from nani_pix_bot.commands import (
    inventory,
    onboarding,
    season_entries,
    season_feature_links,
    season_navigation,
)
from nani_pix_bot.commands.helpers.bot_menu import refresh_command_menu
from nani_pix_bot.commands.helpers.ids import MAX_ID
from nani_pix_bot.commands.profile import browse, card
from nani_pix_bot.commands.rooms import install as install_rooms
from nani_pix_bot.commands.season_entries import DESTINATIONS, SeasonEntry
from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.cards import StampEntry
from nani_pix_bot.services.cosmetics.profile import Stamp
from nani_pix_bot.services.ny27_social.art import CompanionArt, Pose
from nani_pix_bot.services.rooms.integration import finalize_clubroom


@pytest.fixture
def context(session_factory) -> CallbackContext:
    bot = MagicMock()
    bot.get_chat_member = AsyncMock(return_value=SimpleNamespace(status=ChatMemberStatus.MEMBER))
    bot.set_my_commands = AsyncMock()
    app = MagicMock()
    app.bot = bot
    app.user_data = {1: {}}
    app.bot_data = {
        "session_factory": session_factory,
        "group_chat_id": -100,
        "game_topic_id": 7,
        "bot_username": "nani_example_bot",
        "season_entries": {name: SeasonEntry(AsyncMock()) for name in DESTINATIONS},
    }
    return CallbackContext(app, user_id=1)


def _update(*, private: bool = True, data: str | None = None, viewer: int = 1) -> MagicMock:
    update = MagicMock(spec=Update)
    message = MagicMock(spec=Message)
    message.message_id = 1
    message.reply_text = AsyncMock()
    message.reply_photo = AsyncMock(return_value=message)
    message.message_thread_id = None if private else 7
    chat_type = ChatType.PRIVATE if private else ChatType.SUPERGROUP
    update.effective_chat = SimpleNamespace(type=chat_type, id=1 if private else -100)
    user = SimpleNamespace(id=viewer, username=None, full_name="Player")
    update.effective_user = user
    update.effective_message = message
    update.message = message if data is None else None
    update.callback_query = None
    if data is not None:
        update.callback_query = SimpleNamespace(
            data=data, from_user=user, answer=AsyncMock(), game_short_name=None
        )
    return update


@pytest.fixture
def routes(monkeypatch, context):
    application = MagicMock()
    application.bot_data = {}
    monkeypatch.setattr(season_navigation, "load", lambda: season_entries.entries(context))
    season_navigation.register(application)
    return [c.args[0] for c in application.add_handler.call_args_list]


async def _command(routes, name: str, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    handler = next(c for c in routes if isinstance(c, CommandHandler) and name in c.commands)
    await handler.callback(update, context)


async def _tap(routes, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    handler = next(c for c in routes if isinstance(c, CallbackQueryHandler))
    assert handler.check_update(update)
    await handler.callback(update, context)


def _opener(context: ContextTypes.DEFAULT_TYPE, name: str) -> AsyncMock:
    return cast(AsyncMock, season_entries.entries(context)[name].open)


def test_registry_loads_feature_exports_and_installs_their_callbacks(monkeypatch) -> None:
    callback = CallbackQueryHandler(AsyncMock(), pattern=r"^album:")
    album = SeasonEntry(AsyncMock(), callbacks=(callback,))

    def import_feature(module_name: str) -> SimpleNamespace:
        if module_name.endswith(".album"):
            return SimpleNamespace(season_entry=album)
        if module_name.endswith(".room"):
            return SimpleNamespace()
        raise ModuleNotFoundError(name=module_name)

    monkeypatch.setattr(season_entries, "import_module", import_feature)
    application = MagicMock()
    application.bot_data = {}

    season_navigation.register(application)

    assert application.bot_data["season_entries"] == {"album": album}
    application.add_handlers.assert_called_once_with((callback,))


@pytest.mark.parametrize("name", ["gifts", "trophies"])
async def test_standalone_reward_menu_and_callback_are_wired(monkeypatch, context, name) -> None:
    open_menu, callback = AsyncMock(), AsyncMock()
    feature = SimpleNamespace(
        open_menu=open_menu,
        PREFIX="nyg:" if name == "gifts" else "nyt:",
        **{f"{name}_callback": callback},
    )
    monkeypatch.setattr(
        season_entries,
        "optional_module",
        lambda path: feature if path.endswith(f".{name}") else None,
    )
    context.bot_data["season_entries"] = season_entries.load()
    update = _update()
    context.args = [name]
    await onboarding.start_command(update, context)

    open_menu.assert_awaited_once_with(update.message, context, 1)
    (handler,) = season_entries.entries(context)[name].callbacks
    tap = _update(data=f"{feature.PREFIX}list:0")
    assert handler.check_update(tap)
    assert handler.callback is callback


async def test_social_module_registers_one_shared_callback(monkeypatch, context) -> None:
    social = SimpleNamespace(open_menu=AsyncMock(), callback=AsyncMock(), PREFIX="ny-social:")
    monkeypatch.setattr(
        season_entries,
        "optional_module",
        lambda path: social if path.endswith(".social") else None,
    )
    context.bot_data["season_entries"] = season_entries.load()
    assert not season_entries.entries(context)["friends"].callbacks
    (handler,) = season_entries.entries(context)["companions"].callbacks
    assert handler.callback is social.callback
    context.args = ["friends"]
    update = _update()
    await onboarding.start_command(update, context)
    social.open_menu.assert_awaited_once_with(update.message, context, 1, "friends")


async def test_achievement_catalog_link_checks_membership(monkeypatch, context) -> None:
    open_gallery = AsyncMock()
    monkeypatch.setattr(season_feature_links.newyear_gallery, "open_gallery", open_gallery)
    context.args = ["ach_newyear"]
    dm = _update()
    await onboarding.start_command(dm, context)
    open_gallery.assert_awaited_once_with(dm.message, context, 1)

    open_gallery.reset_mock()
    context.bot.get_chat_member.return_value = SimpleNamespace(status=ChatMemberStatus.LEFT)
    await onboarding.start_command(dm, context)
    open_gallery.assert_not_awaited()
    dm.message.reply_text.assert_awaited_once_with(i18n.t("dm_start.not_a_member", "EN"))


@pytest.mark.parametrize("payload", ["ny_album", "ny_e_2_1"])
async def test_published_archive_links_reach_the_feature(monkeypatch, context, payload) -> None:
    story = SimpleNamespace(open_deep_link=AsyncMock(return_value=True))
    monkeypatch.setattr(season_feature_links, "optional_module", lambda _path: story)
    context.args = [payload]
    dm = _update()
    await onboarding.start_command(dm, context)
    story.open_deep_link.assert_awaited_once_with(dm.message, context, 1)


@pytest.mark.parametrize("lang", ["EN", "RU"])
async def test_both_command_menus_describe_all_wired_destinations(context, lang) -> None:
    await refresh_command_menu(
        context.bot, group_chat_id=-100, lang=lang, season_commands=season_entries.entries(context)
    )
    for call in context.bot.set_my_commands.await_args_list:
        menu = {command.command: command.description for command in call.args[0]}
        for name in DESTINATIONS:
            assert menu[name] == i18n.t(f"commands.{name}", lang)
            assert menu[name] != f"commands.{name}"


async def test_group_command_links_to_private_opening_without_a_player_handle(
    context, routes, session_factory
) -> None:
    with session_factory.begin() as session:
        session.add(Player(telegram_user_id=2, username="room_owner"))
    group = _update(private=False)
    context.args = ["@room_owner"]
    await _command(routes, "room", group, context)
    button = group.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
    assert button.url == "https://t.me/nani_example_bot?start=ny27_room_2"
    opener = _opener(context, "room")
    opener.assert_not_awaited()

    dm = _update()
    context.args = [button.url.split("=")[-1]]
    await onboarding.start_command(dm, context)
    opener.assert_awaited_once_with(dm, context, 2)


async def test_group_without_bot_username_gets_dm_instructions(context, routes) -> None:
    context.bot_data.pop("bot_username")
    group = _update(private=False)
    await _command(routes, "wrapped", group, context)
    group.message.reply_text.assert_awaited_once_with(
        i18n.t("season_nav.dm_no_link", "EN", command="wrapped")
    )


async def test_profile_owner_can_open_their_companions_without_a_bot_handle(
    context, routes
) -> None:
    context.bot_data.pop("bot_username")
    markup = browse.card_keyboard([1], browse.Viewing(1, 1, private=True), "EN", context)
    data = next(
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.text == i18n.t("season_nav.button.companions", "EN")
    )
    assert data == "ny27:1:companions"
    tap = _update(data="ny27:1:companions")
    await _tap(routes, tap, context)
    _opener(context, "companions").assert_awaited_once_with(tap, context, 1)


async def test_commands_in_other_topics_are_ignored(context, routes) -> None:
    group = _update(private=False)
    group.message.message_thread_id = 8
    await _command(routes, "wrapped", group, context)
    group.message.reply_text.assert_not_awaited()


async def test_outsider_cannot_open_from_command_link_or_callback(context, routes) -> None:
    context.bot.get_chat_member.return_value = SimpleNamespace(status=ChatMemberStatus.LEFT)
    dm = _update()
    await _command(routes, "album", dm, context)
    refusal = i18n.t("dm_start.not_a_member", "EN")
    dm.message.reply_text.assert_awaited_once_with(refusal)

    dm.message.reply_text.reset_mock()
    context.args = ["ny27_album"]
    await onboarding.start_command(dm, context)
    dm.message.reply_text.assert_awaited_once_with(refusal)

    tap = _update(data="ny27:1:album")
    await _tap(routes, tap, context)
    tap.callback_query.answer.assert_awaited_once_with(text=refusal, show_alert=True)
    _opener(context, "album").assert_not_awaited()


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ("ny27:2:album", "profile.not_yours"),
        ("ny27:1:retired", "season_nav.unavailable"),
        ("ny27:1:room:53", "profile.gone"),
        ("ny27:1:album:53", "profile.gone"),
        ("ny27:1:clubroom:53", "season_nav.unavailable"),
        (f"ny27:1:room:{MAX_ID + 1}", "season_nav.unavailable"),
    ],
)
async def test_stale_and_invalid_navigation_taps_are_answered(context, routes, data, key) -> None:
    update = _update(data=data)
    await _tap(routes, update, context)
    call = update.callback_query.answer.await_args
    assert call.kwargs["show_alert"]
    assert (call.args[0] if call.args else call.kwargs["text"]) == i18n.t(key, "EN")
    for name in season_entries.entries(context):
        _opener(context, name).assert_not_awaited()


async def test_room_button_reaches_a_player_without_a_username(
    context, routes, session_factory
) -> None:
    with session_factory.begin() as session:
        session.add(Player(telegram_user_id=MAX_ID))
    markup = browse.card_keyboard(
        [1, MAX_ID], browse.Viewing(1, MAX_ID, private=True), "RU", context
    )
    buttons = [
        button
        for row in markup.inline_keyboard
        for button in row
        if isinstance(button.callback_data, str) and button.callback_data.startswith("ny27:")
    ]
    assert [(b.text, b.callback_data) for b in buttons] == [
        (i18n.t("season_nav.button.room", "RU"), f"ny27:1:room:{MAX_ID}")
    ]
    data = buttons[0].callback_data
    assert isinstance(data, str)
    tap = _update(data=data)
    await _tap(routes, tap, context)
    _opener(context, "room").assert_awaited_once_with(tap, context, MAX_ID)
    assert len(f"ny27:{MAX_ID}:room:{MAX_ID}".encode()) <= 64


async def test_inventory_lists_only_wired_destinations_after_close(
    context, routes, session_factory
) -> None:
    now = datetime.now(UTC)
    with session_factory.begin() as session:
        settings.set_language(session, "RU")
        session.add(
            SeasonSchedule(
                run_id="newyear_1",
                start_at=now - timedelta(days=12),
                end_at=now - timedelta(days=1),
                status=SeasonStatus.ENDED,
                created_by=1,
            )
        )
    opener = AsyncMock()
    context.bot_data["season_entries"] = {"album": SeasonEntry(opener)}
    dm = _update()
    await inventory.inventory_command(dm, context)
    keyboard = dm.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
    ((button,),) = keyboard
    assert button.text == i18n.t("season_nav.button.album", "RU")
    tap = _update(data=button.callback_data)
    await _tap(routes, tap, context)
    opener.assert_awaited_once_with(tap, context, 1)


@pytest.mark.parametrize("lang", ["EN", "RU"])
async def test_profile_showcase_leaves_existing_stamps_intact(
    context, session_factory, monkeypatch, lang
) -> None:
    companion = CompanionArt("mochi", Pose.IDLE)
    trophy = "midnight_champion"
    monkeypatch.setattr(card, "fetch_avatar", AsyncMock(return_value=None))
    render = MagicMock(return_value=b"profile")
    monkeypatch.setattr(card, "render_profile_card", render)
    with session_factory() as session:
        view, headline = card.load(session, 1, lang)
    view = replace(
        view, stamps=(Stamp("sakura_1", "Sakura", gold=True),), companion=companion, trophy=trophy
    )
    _, caption = await card.photo(context, view, headline, lang)
    rendered = render.call_args.args[0]
    assert rendered.stamps == (StampEntry("Sakura", True, None),)
    assert rendered.companion == companion
    showcase = [
        i18n.t("social.profile_pet", lang, name=i18n.t("social.pet.mochi.name", lang)),
        i18n.t("trophies.pin", lang, trophy=i18n.t(f"trophies.name.{trophy}", lang)),
    ]
    assert caption.splitlines()[-2:] == showcase
    assert all(caption.splitlines().count(line) == 1 for line in showcase)


@pytest.mark.parametrize("lang", ["EN", "RU"])
async def test_real_season_menus_open_after_close(context, session_factory, log_records, lang):
    now = datetime.now(UTC)
    with session_factory.begin() as session:
        settings.set_language(session, lang)
        session.add(Player(telegram_user_id=1))
        season = SeasonSchedule(
            run_id="newyear_1",
            start_at=now - timedelta(days=12),
            started_at=now - timedelta(days=12),
            end_at=now - timedelta(days=1),
            ended_at=now - timedelta(days=1),
            status=SeasonStatus.ENDED,
            created_by=1,
        )
        session.add(season)
        session.flush()
        finalize_clubroom(session, season, now)

    application = MagicMock(bot_data=context.bot_data)
    install_rooms(application)
    season_navigation.register(application)
    routes = [call.args[0] for call in application.add_handler.call_args_list]
    assert set(application.bot_data["season_entries"]) == set(DESTINATIONS)
    for name in DESTINATIONS:
        dm = _update()
        await _command(routes, name, dm, context)
        message = dm.message
        assert message.reply_photo.await_count + message.reply_text.await_count == 1, name
        if message.reply_text.await_count:
            assert message.reply_text.await_args.args[0] != i18n.t("season_nav.unavailable", lang)
        reply = message.reply_text.await_args or message.reply_photo.await_args
        markup = reply.kwargs.get("reply_markup")
        if markup is not None:
            for row in markup.inline_keyboard:
                for button in row:
                    if isinstance(button.callback_data, str):
                        assert 1 <= len(button.callback_data.encode()) <= 64
    assert not [record for record in log_records if "missing i18n key" in record.message]
