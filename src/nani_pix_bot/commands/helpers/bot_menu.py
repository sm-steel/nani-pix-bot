"""Telegram Bot-API "/" command-menu registration — shared Telegram-aware
plumbing called from both app.py's startup and /language's callback
handler, not a command handler itself."""

from loguru import logger
from telegram import Bot, BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from nani_pix_bot.services import i18n


async def refresh_command_menu(bot: Bot, *, group_chat_id: int, lang: str) -> None:
    """Registers Telegram's native "/" autocomplete menu, scoped
    separately for DM vs. the group — called on startup and again
    whenever /language changes the bot's language."""
    private_commands = [
        BotCommand("start", i18n.t("commands.start", lang)),
        BotCommand("help", i18n.t("commands.help", lang)),
        BotCommand("newgame", i18n.t("commands.newgame", lang)),
        BotCommand("balance", i18n.t("commands.balance", lang)),
        BotCommand("inventory", i18n.t("commands.inventory", lang)),
        BotCommand("profile", i18n.t("commands.profile", lang)),
        BotCommand("room", i18n.t("commands.room", lang)),
        BotCommand("clubroom", i18n.t("commands.clubroom", lang)),
        BotCommand("companions", i18n.t("commands.companions", lang)),
        BotCommand("friends", i18n.t("commands.friends", lang)),
        BotCommand("gifts", i18n.t("commands.gifts", lang)),
        BotCommand("trophies", i18n.t("commands.trophies", lang)),
        BotCommand("shop", i18n.t("commands.shop", lang)),
        BotCommand("seasonpass", i18n.t("commands.seasonpass", lang)),
        BotCommand("seasonshop", i18n.t("commands.seasonshop", lang)),
        BotCommand("marathon", i18n.t("commands.marathon", lang)),
        BotCommand("album", i18n.t("commands.album", lang)),
        BotCommand("achievements", i18n.t("commands.achievements", lang)),
        BotCommand("standings", i18n.t("commands.standings", lang)),
        BotCommand("leaderboard", i18n.t("commands.leaderboard", lang)),
        BotCommand("history", i18n.t("commands.history", lang)),
        BotCommand("title", i18n.t("commands.title", lang)),
        BotCommand("cosmetics", i18n.t("commands.cosmetics", lang)),
        BotCommand("tip", i18n.t("commands.tip", lang)),
        BotCommand("hex", i18n.t("commands.hex", lang)),
        BotCommand("hexes", i18n.t("commands.hexes", lang)),
        BotCommand("omikuji", i18n.t("commands.omikuji", lang)),
        BotCommand("candles", i18n.t("commands.candles", lang)),
        BotCommand("language", i18n.t("commands.language", lang)),
        # Listed unconditionally, like every other command here: this menu
        # is set once at startup (and on a /language change) for all
        # private chats, so it can't be varied per player — and on a bot
        # with MAL unconfigured, /linkmal answers with "not configured"
        # rather than doing nothing, which is a better dead end than a
        # command nobody can discover.
        BotCommand("linkmal", i18n.t("commands.linkmal", lang)),
        BotCommand("unlinkmal", i18n.t("commands.unlinkmal", lang)),
        BotCommand("stop", i18n.t("commands.stop", lang)),
        BotCommand("stageconfig", i18n.t("commands.stageconfig", lang)),
        BotCommand("setstageconfig", i18n.t("commands.setstageconfig", lang)),
        BotCommand("setstage", i18n.t("commands.setstage", lang)),
        BotCommand("setgamesenabled", i18n.t("commands.setgamesenabled", lang)),
        BotCommand("setautostart", i18n.t("commands.setautostart", lang)),
        BotCommand("pixelconfig", i18n.t("commands.pixelconfig", lang)),
        BotCommand("partialmatch", i18n.t("commands.partialmatch", lang)),
        BotCommand("refund", i18n.t("commands.refund", lang)),
        BotCommand("setwinner", i18n.t("commands.setwinner", lang)),
        BotCommand("timezone", i18n.t("commands.timezone", lang)),
        BotCommand("quiethours", i18n.t("commands.quiethours", lang)),
        BotCommand("season", i18n.t("commands.season", lang)),
        BotCommand("grantitem", i18n.t("commands.grantitem", lang)),
        BotCommand("version", i18n.t("commands.version", lang)),
    ]
    group_commands = [
        BotCommand("guess", i18n.t("commands.guess", lang)),
        BotCommand("bounty", i18n.t("commands.bounty", lang)),
        BotCommand("sharpen", i18n.t("commands.sharpen", lang)),
        BotCommand("correct", i18n.t("commands.correct", lang)),
        BotCommand("skip", i18n.t("commands.skip", lang)),
        BotCommand("pass", i18n.t("commands.pass", lang)),
        BotCommand("status", i18n.t("commands.status", lang)),
        BotCommand("leaderboard", i18n.t("commands.leaderboard", lang)),
        BotCommand("achievements", i18n.t("commands.achievements", lang)),
        BotCommand("standings", i18n.t("commands.standings", lang)),
        BotCommand("balance", i18n.t("commands.balance", lang)),
        BotCommand("inventory", i18n.t("commands.inventory", lang)),
        BotCommand("profile", i18n.t("commands.profile", lang)),
        BotCommand("room", i18n.t("commands.room", lang)),
        BotCommand("clubroom", i18n.t("commands.clubroom", lang)),
        BotCommand("companions", i18n.t("commands.companions", lang)),
        BotCommand("friends", i18n.t("commands.friends", lang)),
        BotCommand("gifts", i18n.t("commands.gifts", lang)),
        BotCommand("trophies", i18n.t("commands.trophies", lang)),
        BotCommand("tip", i18n.t("commands.tip", lang)),
        BotCommand("hex", i18n.t("commands.hex", lang)),
        BotCommand("hexes", i18n.t("commands.hexes", lang)),
        BotCommand("omikuji", i18n.t("commands.omikuji", lang)),
        BotCommand("candles", i18n.t("commands.candles", lang)),
        BotCommand("marathon", i18n.t("commands.marathon", lang)),
        BotCommand("album", i18n.t("commands.album", lang)),
        BotCommand("help", i18n.t("commands.help", lang)),
        BotCommand("version", i18n.t("commands.version", lang)),
    ]
    await bot.set_my_commands(private_commands, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(group_commands, scope=BotCommandScopeChat(chat_id=group_chat_id))
    logger.info("command menu refreshed (lang={language})", language=lang)
