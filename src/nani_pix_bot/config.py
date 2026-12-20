"""Env/.env loading — the only module that reads os.environ directly."""

import os
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

import httpx
from dotenv import load_dotenv

from nani_pix_bot.logging_config import LOG_FORMATS, LogFormat

load_dotenv()


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        msg = f"{name} is not set"
        raise RuntimeError(msg)
    return value


def database_url() -> str:
    return _require("DATABASE_URL")


@dataclass(frozen=True)
class Config:
    bot_token: str
    group_chat_id: int
    game_topic_id: int
    admin_user_ids: list[int]
    log_level: str
    telegram_proxy_url: str | None
    tmdb_read_access_token: str | None
    mal_client_id: str | None
    mal_client_secret: str | None
    mal_redirect_uri: str | None
    mal_token_encryption_key: str | None
    database_url: str
    # Not read by the bot itself (the mariadb container bootstraps from
    # them), but they're in the bot's env too (compose `env_file: .env`),
    # so they're secrets the logging filter must know about.
    mariadb_passwords: tuple[str, ...] = ()
    # text for a terminal or `docker logs`; json for centralized collection
    # (issue #230, see logging_config.py).
    log_format: LogFormat = "text"
    shikimori_proxy_url: str | None = field(default=None, repr=False)
    shikimori_fallback_proxy_url: str | None = field(default=None, repr=False)

    def secret_values(self) -> list[str]:
        """Every configured secret, by exact value — what logging_config's
        filter masks (issue #184). Shikimori proxy credentials can appear
        URL-encoded or decoded. Drop empty values before masking."""
        candidates = [
            self.bot_token,
            self.tmdb_read_access_token,
            self.mal_client_secret,
            self.mal_token_encryption_key,
            urlsplit(self.database_url).password,
            urlsplit(self.telegram_proxy_url or "").password,
            *self.mariadb_passwords,
        ]
        for proxy in (self.shikimori_proxy_url, self.shikimori_fallback_proxy_url):
            if proxy:
                parts = urlsplit(proxy)
                username, password = parts.username or "", parts.password or ""
                candidates.extend((proxy, username, password, unquote(username), unquote(password)))
        return [value for value in candidates if value]


def _log_format() -> LogFormat:
    raw = os.environ.get("LOG_FORMAT", "text").strip().lower()
    for fmt in LOG_FORMATS:
        if raw == fmt:
            return fmt
    msg = f"LOG_FORMAT must be one of {', '.join(LOG_FORMATS)}, got {raw!r}"
    raise RuntimeError(msg)


def _shikimori_proxy(name: str) -> str | None:
    value = os.environ.get(name)
    if not value:
        return None
    try:
        url = httpx.URL(value)
        valid_endpoint = url.scheme == "http" and bool(url.host)
        valid_port = url.port is None or 1 <= url.port <= 65535
        has_credentials = bool(url.username and url.password)
        only_authority = url.raw_path == b"/" and not url.fragment
        if all((valid_endpoint, valid_port, has_credentials, only_authority)):
            return value
    except httpx.InvalidURL:
        pass
    msg = f"{name} must be an authenticated http proxy url"
    raise RuntimeError(msg)


def load_config() -> Config:
    admin_ids_raw = os.environ.get("ADMIN_USER_IDS", "")
    admin_user_ids = [int(chunk) for chunk in admin_ids_raw.split(",") if chunk.strip()]
    shikimori_proxy = _shikimori_proxy("SHIKIMORI_PROXY_URL")
    shikimori_fallback = _shikimori_proxy("SHIKIMORI_FALLBACK_PROXY_URL")
    if shikimori_fallback and not shikimori_proxy:
        raise RuntimeError("SHIKIMORI_FALLBACK_PROXY_URL requires SHIKIMORI_PROXY_URL")
    return Config(
        bot_token=_require("BOT_TOKEN"),
        group_chat_id=int(_require("GROUP_CHAT_ID")),
        game_topic_id=int(_require("GAME_TOPIC_ID")),
        admin_user_ids=admin_user_ids,
        log_level=os.environ.get("LOG_LEVEL", "INFO"),
        log_format=_log_format(),
        telegram_proxy_url=os.environ.get("TELEGRAM_PROXY_URL") or None,
        shikimori_proxy_url=shikimori_proxy,
        shikimori_fallback_proxy_url=shikimori_fallback,
        # Optional, unlike every other required field above — a fresh
        # clone with no TMDB key can still run everything except the
        # TMDB identification/screenshot method (which degrades to the
        # existing "service down" messaging rather than crashing).
        tmdb_read_access_token=os.environ.get("TMDB_READ_ACCESS_TOKEN") or None,
        # Optional, and optional together — a fresh clone with none of
        # these set simply never shows the "My MAL list" identification
        # method (same degrade-gracefully precedent as TMDB above).
        # "Together" is enforced at runtime, not here: app.py warns on a
        # partial set, and commands/helpers/mal_config.py's
        # `mal_configured` is the single gate every caller asks (all four
        # or nothing). MAL_TOKEN_ENCRYPTION_KEY must additionally be a
        # valid Fernet key (44 url-safe-base64 chars); app.py's
        # `_usable_mal_encryption_key` constructs one at startup to check
        # that and disables linking if it can't, since
        # services/security/token_crypto.py builds its Fernet lazily
        # inside encrypt()/decrypt() and would otherwise only fail on a
        # player's first real write.
        mal_client_id=os.environ.get("MAL_CLIENT_ID") or None,
        mal_client_secret=os.environ.get("MAL_CLIENT_SECRET") or None,
        mal_redirect_uri=os.environ.get("MAL_REDIRECT_URI") or None,
        mal_token_encryption_key=os.environ.get("MAL_TOKEN_ENCRYPTION_KEY") or None,
        database_url=database_url(),
        mariadb_passwords=tuple(
            os.environ.get(name, "") for name in ("MARIADB_PASSWORD", "MARIADB_ROOT_PASSWORD")
        ),
    )
