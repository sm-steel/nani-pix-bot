"""Inspect the existing Telegram pack through read-only Bot API methods."""

import logging
import os
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from dotenv import dotenv_values
from PIL import Image
from telegram import Bot
from telegram.constants import StickerSetLimit
from telegram.error import BadRequest, TelegramError
from telegram.request import HTTPXRequest

from .art import existing_image, pixel_digest
from .manifest import PACK, ROOT, Sticker


@dataclass(frozen=True)
class ExistingSticker:
    """Public sticker metadata and an optional static pixel fingerprint."""

    position: int
    unique_id: str
    emoji: str
    format: str
    pixels: str | None


async def _fetch(bot: Bot, previews: dict[int, Image.Image]) -> list[ExistingSticker]:
    try:
        pack = await bot.get_sticker_set(PACK)
    except BadRequest as exc:
        if str(exc).casefold() in {"stickerset_invalid", "sticker set not found"}:
            raise PackLookupError(f"telegram reports {PACK} as an invalid sticker set") from None
        raise PackLookupError(f"telegram rejected the {PACK} sticker set lookup") from None
    if pack.name.casefold() != PACK or pack.sticker_type != "regular":
        raise ValueError(f"{PACK} is not the expected regular sticker pack")
    existing = []
    for position, sticker in enumerate(pack.stickers, start=1):
        kind = "animated" if sticker.is_animated else "video" if sticker.is_video else "static"
        pixels = None
        if kind == "static":
            image = await _static_image(bot, sticker.file_id, position)
            previews[position] = image
            pixels = pixel_digest(image)
        existing.append(
            ExistingSticker(position, sticker.file_unique_id, sticker.emoji or "", kind, pixels)
        )
    return existing


class PackLookupError(RuntimeError):
    """A read-only lookup failed and no complete snapshot is available."""


async def _static_image(bot: Bot, file_id: str, position: int) -> Image.Image:
    try:
        file = await bot.get_file(file_id)
        return existing_image(bytes(await file.download_as_bytearray()))
    except (TelegramError, ValueError):
        raise PackLookupError(f"telegram sticker {position} could not be read") from None


def _credentials() -> tuple[str, str | None]:
    local = dotenv_values(ROOT / ".env") if (ROOT / ".env").is_file() else {}
    token = os.environ.get("BOT_TOKEN") or local.get("BOT_TOKEN")
    if not token:
        raise ValueError("bot_token is missing from the environment and worktree .env")
    return token, os.environ.get("TELEGRAM_PROXY_URL") or local.get("TELEGRAM_PROXY_URL")


async def fetch_pack(
    token: str, proxy: str | None, previews: dict[int, Image.Image]
) -> list[ExistingSticker]:
    """Fetch pack metadata and static sticker pixels without changing Telegram state."""
    original_levels = {}
    for namespace in ("httpx", "httpcore", "telegram"):
        noisy = logging.getLogger(namespace)
        original_levels[noisy] = noisy.level
        noisy.setLevel(logging.CRITICAL)
    try:
        async with HTTPXRequest(proxy=proxy) as request:
            return await _fetch(Bot(token, request=request), previews)
    except PackLookupError as exc:
        raise ValueError(str(exc)) from None
    except (TelegramError, OSError) as exc:
        reason = type(exc).__name__.lower()
        raise ValueError(f"{PACK} read-only telegram lookup was unsuccessful ({reason})") from None
    except (ImportError, ValueError):
        raise ValueError(f"{PACK} telegram configuration or pack response is invalid") from None
    finally:
        for noisy, level in original_levels.items():
            noisy.setLevel(level)


def _matches(
    existing: list[ExistingSticker], planned: list[Sticker], images: dict[str, Image.Image]
) -> dict[str, dict[str, list[int]]]:
    by_emoji: dict[str, list[int]] = defaultdict(list)
    by_pixels: dict[str, list[int]] = defaultdict(list)
    for sticker in existing:
        by_emoji[sticker.emoji.replace("\ufe0f", "")].append(sticker.position)
        if sticker.pixels is not None:
            by_pixels[sticker.pixels].append(sticker.position)
    return {
        "emoji_overlaps": {
            entry["file"]: by_emoji[key]
            for entry in planned
            if (key := entry["emoji"].replace("\ufe0f", "")) in by_emoji
        },
        "exact_pixel_duplicates": {
            name: by_pixels[digest]
            for name, image in images.items()
            if (digest := pixel_digest(image)) in by_pixels
        },
    }


async def inspect_pack(
    planned: list[Sticker], images: dict[str, Image.Image], previews: dict[int, Image.Image]
) -> tuple[dict[str, object], bool]:
    """Report inventory, capacity and candidate overlaps and flag blocked batches."""
    existing = await fetch_pack(*_credentials(), previews)
    return inventory_report(existing, planned, images)


def inventory_report(
    existing: list[ExistingSticker], planned: list[Sticker], images: dict[str, Image.Image]
) -> tuple[dict[str, object], bool]:
    """Build a credential-free snapshot with one-based pack positions."""
    limit = StickerSetLimit.MAX_STATIC_STICKERS
    available = max(0, limit - len(existing))
    fits = available >= len(planned)
    matches = _matches(existing, planned, images)
    return {
        "pack": PACK,
        "checked_at": datetime.now(UTC).isoformat(),
        "limit": limit,
        "existing_count": len(existing),
        "available": available,
        "requested": len(planned),
        "fits": fits,
        "candidate_files_compared": len(images),
        "stickers": [asdict(sticker) for sticker in existing],
        **matches,
    }, fits and not matches["exact_pixel_duplicates"]
