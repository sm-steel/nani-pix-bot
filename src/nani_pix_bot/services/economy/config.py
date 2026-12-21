"""Admin-tunable currency amounts. Defaults are the constants below (the
single source of truth — DRY per CLAUDE.md); `currency_config` rows hold
only what an admin changed via /pixelconfig."""

import enum
from collections.abc import Mapping
from types import MappingProxyType

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.currency_config import CurrencyConfig


class EconomyKey(enum.StrEnum):
    STARTING_BALANCE = "starting_balance"
    WRONG_GUESS = "wrong_guess"
    WRONG_GUESS_CAP = "wrong_guess_cap"
    FIRST_GUESS = "first_guess"
    WIN_STAGE_1 = "win_stage_1"
    WIN_STAGE_2 = "win_stage_2"
    WIN_STAGE_3 = "win_stage_3"
    WIN_STAGE_4 = "win_stage_4"
    WIN_STAGE_5 = "win_stage_5"
    SETTER = "setter"
    PROMPT_TURN = "prompt_turn"
    CLUE_BLUEPRINT = "clue_blueprint"
    CLUE_RANDOM_LETTER = "clue_random_letter"
    CLUE_YEAR = "clue_year"
    CLUE_GENRES = "clue_genres"
    CLUE_STUDIO = "clue_studio"
    CLUE_SCREENSHOT = "clue_screenshot"
    CLUE_SCREENSHOT_STEP = "clue_screenshot_step"
    CLUE_TILE = "clue_tile"
    SHARPEN = "sharpen"
    CLUE_CASHBACK_PERCENT = "clue_cashback_percent"
    DISPUTED_WIN_BONUS = "disputed_win_bonus"
    ACHIEVEMENT_BRONZE = "achievement_bronze"
    ACHIEVEMENT_SILVER = "achievement_silver"
    ACHIEVEMENT_GOLD = "achievement_gold"
    ACHIEVEMENT_PLATINUM = "achievement_platinum"


DEFAULT_AMOUNTS: Mapping[EconomyKey, int] = MappingProxyType(
    {
        EconomyKey.STARTING_BALANCE: 50,
        EconomyKey.WRONG_GUESS: 2,
        EconomyKey.WRONG_GUESS_CAP: 10,
        EconomyKey.FIRST_GUESS: 5,
        EconomyKey.WIN_STAGE_1: 40,
        EconomyKey.WIN_STAGE_2: 30,
        EconomyKey.WIN_STAGE_3: 25,
        EconomyKey.WIN_STAGE_4: 20,
        EconomyKey.WIN_STAGE_5: 15,
        EconomyKey.SETTER: 15,
        EconomyKey.PROMPT_TURN: 10,
        EconomyKey.CLUE_BLUEPRINT: 70,
        EconomyKey.CLUE_RANDOM_LETTER: 50,
        EconomyKey.CLUE_YEAR: 25,
        EconomyKey.CLUE_GENRES: 35,
        EconomyKey.CLUE_STUDIO: 45,
        EconomyKey.CLUE_SCREENSHOT: 150,
        EconomyKey.CLUE_SCREENSHOT_STEP: 75,
        EconomyKey.CLUE_TILE: 100,
        EconomyKey.SHARPEN: 250,
        EconomyKey.CLUE_CASHBACK_PERCENT: 50,
        EconomyKey.DISPUTED_WIN_BONUS: 30,
        EconomyKey.ACHIEVEMENT_BRONZE: 25,
        EconomyKey.ACHIEVEMENT_SILVER: 75,
        EconomyKey.ACHIEVEMENT_GOLD: 200,
        EconomyKey.ACHIEVEMENT_PLATINUM: 500,
    }
)

# Prices a purchase (clue or /sharpen) charges as-is; wallet.transfer rejects 0, so they stay >= 1.
# (CLUE_SCREENSHOT_STEP is a surcharge, not a price: 0 is fine.)
PRICE_KEYS: frozenset[EconomyKey] = frozenset(
    {
        EconomyKey.CLUE_BLUEPRINT,
        EconomyKey.CLUE_RANDOM_LETTER,
        EconomyKey.CLUE_YEAR,
        EconomyKey.CLUE_GENRES,
        EconomyKey.CLUE_STUDIO,
        EconomyKey.CLUE_SCREENSHOT,
        EconomyKey.CLUE_TILE,
        EconomyKey.SHARPEN,
    }
)

PERCENT_MAX = 100

# Percentages: capped at 100.
PERCENT_KEYS: frozenset[EconomyKey] = frozenset({EconomyKey.CLUE_CASHBACK_PERCENT})

# Index i is the win reward for stage number i + 1.
WIN_STAGE_KEYS: tuple[EconomyKey, ...] = (
    EconomyKey.WIN_STAGE_1,
    EconomyKey.WIN_STAGE_2,
    EconomyKey.WIN_STAGE_3,
    EconomyKey.WIN_STAGE_4,
    EconomyKey.WIN_STAGE_5,
)


def get_amounts(session: Session) -> dict[EconomyKey, int]:
    """Every amount, overrides applied. Rows for keys this version doesn't
    know (e.g. left behind by a rollback) are ignored."""
    overrides = {row.key: row.value for row in session.scalars(select(CurrencyConfig))}
    return {key: overrides.get(key.value, default) for key, default in DEFAULT_AMOUNTS.items()}


def set_amount(session: Session, key: EconomyKey, value: int) -> None:
    if value < 0:
        msg = f"Currency amount for {key} cannot be negative: {value}"
        raise ValueError(msg)
    if key in PRICE_KEYS and value < 1:
        msg = f"Price for {key} must be at least 1: {value}"
        raise ValueError(msg)
    if key in PERCENT_KEYS and value > PERCENT_MAX:
        msg = f"Percentage for {key} must be at most {PERCENT_MAX}: {value}"
        raise ValueError(msg)
    row = session.get(CurrencyConfig, key.value)
    if row is None:
        session.add(CurrencyConfig(key=key.value, value=value))
    else:
        row.value = value
    logger.debug("currency config {key} set to {value}", key=key.value, value=value)
