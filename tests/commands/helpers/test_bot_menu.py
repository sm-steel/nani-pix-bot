from unittest.mock import AsyncMock, MagicMock

from telegram import BotCommandScopeAllPrivateChats, BotCommandScopeChat

from nani_pix_bot.commands.helpers.bot_menu import refresh_command_menu
from nani_pix_bot.commands.season_entries import DESTINATIONS


async def test_refresh_command_menu_sets_private_and_group_scopes() -> None:
    bot = MagicMock()
    bot.set_my_commands = AsyncMock()

    await refresh_command_menu(bot, group_chat_id=555, lang="en", season_commands=DESTINATIONS)

    assert bot.set_my_commands.await_count == 2
    calls = bot.set_my_commands.await_args_list

    private_call = next(
        c for c in calls if isinstance(c.kwargs["scope"], BotCommandScopeAllPrivateChats)
    )
    private_commands = {c.command for c in private_call.args[0]}
    assert private_commands == {
        "start",
        "help",
        "newgame",
        "balance",
        "inventory",
        "profile",
        "room",
        "clubroom",
        "companions",
        "friends",
        "gifts",
        "trophies",
        "shop",
        "seasonpass",
        "seasonshop",
        "marathon",
        "album",
        "wrapped",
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

    group_call = next(c for c in calls if isinstance(c.kwargs["scope"], BotCommandScopeChat))
    assert group_call.kwargs["scope"].chat_id == 555
    group_commands = {c.command for c in group_call.args[0]}
    assert group_commands == {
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
        "room",
        "clubroom",
        "companions",
        "friends",
        "gifts",
        "trophies",
        "tip",
        "hex",
        "hexes",
        "omikuji",
        "candles",
        "help",
        "marathon",
        "album",
        "wrapped",
        "version",
    }


async def test_every_menu_command_has_a_description_in_both_languages() -> None:
    for lang in ("en", "ru"):
        bot = MagicMock()
        bot.set_my_commands = AsyncMock()
        await refresh_command_menu(bot, group_chat_id=1, lang=lang, season_commands=DESTINATIONS)
        for call in bot.set_my_commands.await_args_list:
            for command in call.args[0]:
                assert command.description != f"commands.{command.command}"
