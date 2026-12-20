from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import BotCommandScopeAllPrivateChats, BotCommandScopeChat

from nani_pix_bot.commands import season_navigation
from nani_pix_bot.commands.helpers.bot_menu import refresh_command_menu
from nani_pix_bot.commands.season_entries import DESTINATIONS
from nani_pix_bot.services import i18n


@pytest.fixture
def season_commands():
    application = MagicMock()
    application.bot_data = {}
    season_navigation.register(application)
    registered = application.bot_data["season_entries"]
    assert set(registered) == set(DESTINATIONS)
    return registered


async def test_refresh_command_menu_sets_private_and_group_scopes(season_commands) -> None:
    bot = MagicMock()
    bot.set_my_commands = AsyncMock()

    await refresh_command_menu(bot, group_chat_id=555, lang="en", season_commands=season_commands)

    assert bot.set_my_commands.await_count == 2
    calls = bot.set_my_commands.await_args_list

    private_call = next(
        c for c in calls if isinstance(c.kwargs["scope"], BotCommandScopeAllPrivateChats)
    )
    private_commands = {c.command for c in private_call.args[0]}
    assert len(private_commands) == len(private_call.args[0])
    assert (
        private_commands
        == {
            "start",
            "help",
            "newgame",
            "balance",
            "inventory",
            "profile",
            "shop",
            "seasonpass",
            "seasonshop",
            "achievements",
            "standings",
            "leaderboard",
            "history",
            "title",
            "cosmetics",
            "tip",
            "hex",
            "hexes",
            "omikuji",
            "candles",
            "language",
            "stop",
            "stageconfig",
            "setstageconfig",
            "setstage",
            "setgamesenabled",
            "setautostart",
            "pixelconfig",
            "partialmatch",
            "refund",
            "setwinner",
            "timezone",
            "quiethours",
            "season",
            "grantitem",
            "version",
            "linkmal",
            "unlinkmal",
        }
        | season_commands.keys()
    )

    group_call = next(c for c in calls if isinstance(c.kwargs["scope"], BotCommandScopeChat))
    assert group_call.kwargs["scope"].chat_id == 555
    group_commands = {c.command for c in group_call.args[0]}
    assert len(group_commands) == len(group_call.args[0])
    assert (
        group_commands
        == {
            "guess",
            "bounty",
            "sharpen",
            "correct",
            "skip",
            "pass",
            "status",
            "leaderboard",
            "achievements",
            "standings",
            "balance",
            "inventory",
            "profile",
            "tip",
            "hex",
            "hexes",
            "omikuji",
            "candles",
            "help",
            "version",
        }
        | season_commands.keys()
    )


async def test_every_menu_command_has_a_description_in_both_languages(season_commands) -> None:
    for lang in ("en", "ru"):
        bot = MagicMock()
        bot.set_my_commands = AsyncMock()
        await refresh_command_menu(bot, group_chat_id=1, lang=lang, season_commands=season_commands)
        for call in bot.set_my_commands.await_args_list:
            commands = {c.command: c.description for c in call.args[0]}
            assert season_commands.keys() <= commands.keys()
            for command in call.args[0]:
                key = f"commands.{command.command}"
                assert command.description == i18n.t(key, lang) != key
