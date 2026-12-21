from datetime import UTC, datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy import JSON, BigInteger, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nani_pix_bot.models.base import Base
from nani_pix_bot.models.enums import (
    DEFAULT_ALGORITHM,
    ClueScreenshotMode,
    GameStatus,
    PixelAlgorithm,
    PixelStage,
    Provider,
    SetupStep,
)
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season_progress import CONTENT_KEY_LENGTH

# Generous headroom over any observed anime title length.
TITLE_LENGTH = 255
# A Provider value plus headroom — same length as `source` below.
SCREENSHOT_SOURCE_LENGTH = 16
# The longest ClueScreenshotMode value plus headroom.
CLUE_SCREENSHOT_MODE_LENGTH = 16
# A length this large just tells MariaDB to pick LONGBLOB over
# BLOB/MEDIUMBLOB (see services/pixelate/render.py's docstring on why no image
# bytes are ever this large in practice, but LONGBLOB costs nothing
# extra to declare) — see ARCHITECTURE.md's schema table.
IMAGE_COLUMN_LENGTH = 2**32 - 1


class Game(Base):
    """One round of the guessing game — see MECHANICS.md and ARCHITECTURE.md."""

    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True)
    starter_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.telegram_user_id"))
    anilist_id: Mapped[int | None] = mapped_column(default=None)
    # One column per identification provider — reused for a screenshot
    # cross-search's resolved id too, even when that provider wasn't
    # the identification source (see screenshot_source below, and
    # MECHANICS.md's "Starting a game" section).
    shikimori_id: Mapped[int | None] = mapped_column(default=None)
    tenrai_id: Mapped[int | None] = mapped_column(default=None)
    tmdb_id: Mapped[int | None] = mapped_column(default=None)
    title_romaji: Mapped[str | None] = mapped_column(String(TITLE_LENGTH), default=None)
    title_english: Mapped[str | None] = mapped_column(String(TITLE_LENGTH), default=None)
    title_native: Mapped[str | None] = mapped_column(String(TITLE_LENGTH), default=None)
    title_russian: Mapped[str | None] = mapped_column(String(TITLE_LENGTH), default=None)
    synonyms: Mapped[list[str] | None] = mapped_column(JSON, default=None)
    # The creator's "numbers matter" switch (issues #344/#345): when True,
    # guess matching and the text clues keep this game's digits, ordinals
    # and roman numerals instead of ignoring them. None means the creator
    # hasn't answered yet — treated as False, but it's what tells setup
    # the "do the numbers matter?" question is still to be asked. See
    # MECHANICS.md's "Guess matching" and "Starting a game".
    numbers_matter: Mapped[bool | None] = mapped_column(default=None)
    # More names for the anime found on the other providers during setup
    # (issues #347/#348), as [{"text": ..., "selected": bool}] for the
    # creator's checkbox step. None while the background search hasn't
    # reported (or never ran); [] once it found nothing or the creator is
    # done with them. Only meaningful while status is SETUP.
    alias_suggestions: Mapped[list[dict] | None] = mapped_column(JSON, default=None)
    # The identified anime's MAL genres/themes, fetched only during a gated
    # season (services/seasons/gate.py).
    anime_tags: Mapped[list[dict] | None] = mapped_column(JSON, default=None)
    clue_metadata: Mapped[dict[str, int | list[str] | str] | None] = mapped_column(
        JSON(none_as_null=True)
    )
    # Provider URL(s) of the image(s) in play — the extra-screenshot clue never
    # sells one of these. None for an uploaded photo.
    shown_screenshot_urls: Mapped[list[str] | None] = mapped_column(JSON, default=None)
    # Which identification method staged this game's title/synonyms — a
    # Provider, or "manual", which is deliberately outside that enum
    # because it names the *absence* of an automatic provider rather than
    # one of them (see Provider's docstring). See
    # services/game/state.py's stage_result()/stage_manual_entry().
    #
    # The explicit String(16) on this column, and String(...) on the two
    # screenshot columns below, are load-bearing and must stay: drop one
    # and SQLAlchemy auto-infers a native sa.Enum(Provider) column from
    # the annotation instead, which persists member *names*
    # ("SHIKIMORI") rather than the values every existing row already
    # holds — with no migration behind it and no error until something
    # reads the column back. GameStatus/PixelStage/SetupStep genuinely
    # do get native sa.Enum columns, created by their own migrations;
    # these three deliberately must not. Guarded by
    # tests/models/test_game.py's
    # test_provider_columns_store_the_value_not_the_member_name.
    source: Mapped[Provider | Literal["manual"]] = mapped_column(
        String(16), default=Provider.ANILIST
    )
    # Image provenance, and nothing else: which provider's *_id column
    # above is currently backing original_image, or None when there is
    # no API-sourced image — a genuine
    # upload, or no image staged yet. Written only where original_image
    # itself is written from a gallery pick
    # (commands/dm_start/screenshot_gallery.py).
    screenshot_source: Mapped[Provider | None] = mapped_column(
        String(SCREENSHOT_SOURCE_LENGTH), default=None
    )
    # Picker state, and nothing else: which provider the screenshot
    # picker is currently *resolving* an anime for, i.e. which provider
    # a typed DM message would be searched against. Set when a
    # screenshot-source button is tapped (commands/dm_start/
    # screenshots.py) and kept for as long as a typed query is still
    # meaningful — a cross-provider gallery's "Wrong anime? Search
    # again" correction, or any failure screen the starter was dropped
    # back onto — so that flow state stays DB-derived rather than
    # in-memory (see issue #11). Cleared once there is nothing left to
    # resolve: a same-provider gallery (the id came from identification,
    # and no correction is offered) or a finished pick. Deliberately
    # *not* screenshot_source: the picker being on a provider says
    # nothing about where the stored image came from, and conflating
    # the two let a genuine upload delete an identification provider id
    # (see MECHANICS.md's "Starting a game").
    screenshot_picker_provider: Mapped[Provider | None] = mapped_column(
        String(SCREENSHOT_SOURCE_LENGTH), default=None
    )
    # Only meaningful while status is SETUP — see SetupStep's docstring.
    setup_step: Mapped[SetupStep] = mapped_column(default=SetupStep.PICKING_METHOD)
    # The current game's original screenshot, stored directly rather
    # than as a Telegram file_id — removes any dependency on Telegram
    # continuing to serve a given file_id for the life of a game (a
    # deleted message, an expired id, etc.), and makes the traditional
    # upload flow and an API-picked screenshot fully symmetric: both
    # just need "obtain bytes once, store them." Deferred so routine
    # `games` queries (status checks, the /guess hot path) don't pull a
    # multi-hundred-KB blob every time. Cleared once the reveal message
    # is confirmed sent — see MECHANICS.md's "Cleanup" note under
    # Winning/Ending unsolved.
    original_image: Mapped[bytes | None] = mapped_column(
        LargeBinary(length=IMAGE_COLUMN_LENGTH), deferred=True, default=None
    )
    # How each pixelation block's colour is chosen, picked by the starter
    # from the confirmation preview (see commands/dm_start/preview.py).
    # Stored per game rather than read from a setting at render time
    # because stages 2-5 are rendered much later, from other handlers and
    # background jobs: a mid-round change to a shared setting would make
    # a game's later stages look unlike the ones already posted.
    #
    # Unlike `source`/`screenshot_source` above, this is a genuine native
    # sa.Enum column (like status/current_stage/setup_step) — the
    # String(16) warning there is about columns whose existing rows hold
    # Provider *values*; nothing predates this one.
    pixel_algorithm: Mapped[PixelAlgorithm] = mapped_column(default=DEFAULT_ALGORITHM)
    # Where the shop's "Extra screenshot" clues come from (issue #450), set
    # on the preview's clue panel and frozen once the game goes live. The
    # author's list itself is the clue_author_screenshots table. A plain
    # String like `source` above, so it stores the value, not the name.
    clue_screenshot_mode: Mapped[ClueScreenshotMode] = mapped_column(
        String(CLUE_SCREENSHOT_MODE_LENGTH),
        default=ClueScreenshotMode.RANDOM,
        server_default=ClueScreenshotMode.RANDOM.value,
    )
    status: Mapped[GameStatus] = mapped_column(default=GameStatus.SETUP)
    current_stage: Mapped[PixelStage | None] = mapped_column(default=None)
    wrong_guess_count: Mapped[int] = mapped_column(default=0)
    # Never resets (unlike wrong_guess_count, which resets on stage
    # advance) — used to gate /correct on at least one real attempt.
    total_guess_count: Mapped[int] = mapped_column(default=0)
    # The season the game was activated in (services/game/state.py's
    # activate_game); NULL outside seasons. Its XP counts for that season
    # even if it ends after the season's end_at (seasons spec §1).
    season_id: Mapped[int | None] = mapped_column(
        ForeignKey("season_schedule.id"), default=None, index=True
    )
    # Season mechanics (Halloween): the HauntTwist applied to this game, if any.
    # A plain String so it stores the value, like `source` above.
    haunt_twist: Mapped[str | None] = mapped_column(String(16), default=None)
    # The season's boss game (the Gashadokuro).
    boss_game: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    glitch_key: Mapped[str | None] = mapped_column(String(CONTENT_KEY_LENGTH), default=None)
    glitch_seed: Mapped[int | None] = mapped_column(BigInteger, default=None)
    season_companions: Mapped[dict[str, str] | None] = mapped_column(JSON(none_as_null=True))
    # Activated on the run's event day.
    event_day: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    winner_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("players.telegram_user_id"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    # TurnState.turn_received_at at creation time (set when the turn is
    # handed to a specific player; None if it was open to anyone) — the
    # prompt-turn currency bonus compares it with created_at (services/economy/earning.py).
    turn_received_at: Mapped[datetime | None] = mapped_column(default=None)
    # When the game went ACTIVE (services/game/state.py's activate_game) —
    # created_at is when setup *started*. Speed Demon measures from here.
    # NULL for games activated before this column existed.
    activated_at: Mapped[datetime | None] = mapped_column(default=None)
    scheduled_end_at: Mapped[datetime | None] = mapped_column(default=None)
    # When the game reached WON or UNSOLVED — set by services/game/state.py's
    # _win()/force_unsolved(), which every ending goes through. NULL while
    # SETUP/ACTIVE, and for games that ended before it was first written
    # (issue #239). A /stop deletes the row instead.
    ended_at: Mapped[datetime | None] = mapped_column(default=None)
    # created_at + 1h — see services/game/state.py's SETUP_ABANDON_DELAY. Only
    # meaningful while status is SETUP.
    setup_deadline: Mapped[datetime | None] = mapped_column(default=None)
    # Reset on every /guess (right or wrong) — see services/game/state.py's
    # INACTIVITY_NUDGE_DELAY/INACTIVITY_ADVANCE_DELAY. Only meaningful
    # while status is ACTIVE.
    inactivity_nudge_at: Mapped[datetime | None] = mapped_column(default=None)
    inactivity_advance_at: Mapped[datetime | None] = mapped_column(default=None)
    # HARD MODE: populated only for bot-autostarted games (see
    # services/game/autostart.py — added in a later task); always
    # False/None for a normal (starter-initiated) game. A hard-mode game
    # has two turns played against the same screenshot pair, so
    # hard_mode_image_a/_b hold that one pair for the whole game rather
    # than one column set per turn — only the pixelation width differs
    # between turns. original_image itself is left unpopulated for these
    # games. hard_mode_turn is 1 or 2, deliberately a plain int rather
    # than a new enum — no admin config, no third value.
    hard_mode: Mapped[bool] = mapped_column(default=False)
    hard_mode_turn: Mapped[int | None] = mapped_column(default=None)
    # HARD MODE clue discount in percent (issue #254), frozen when the bot
    # starts the game so the number announced in its first post never shifts.
    # 0 for normal games.
    hard_mode_clue_discount: Mapped[int] = mapped_column(default=0)
    hard_mode_image_a: Mapped[bytes | None] = mapped_column(
        LargeBinary(length=IMAGE_COLUMN_LENGTH), deferred=True, default=None
    )
    hard_mode_image_b: Mapped[bytes | None] = mapped_column(
        LargeBinary(length=IMAGE_COLUMN_LENGTH), deferred=True, default=None
    )
    # Only meaningful while status is VOTING (issue #252): when the vote
    # closes (jobs/timers/vote.py), and the ballot message to edit.
    vote_deadline_at: Mapped[datetime | None] = mapped_column(default=None)
    vote_message_id: Mapped[int | None] = mapped_column(default=None)

    starter: Mapped[Player] = relationship(foreign_keys=[starter_id])
    winner: Mapped[Player | None] = relationship(foreign_keys=[winner_id])

    @property
    def bot_hosted(self) -> bool:
        """Nani Pix started this game, so it has no human host: a HARD MODE
        game or the season's boss. No host rewards (setter 💠, host XP and 🪙,
        period host points) and no hosting credit. `bot_hosted_clause()` is
        the same test in SQL; `services.events.bot_hosted` reads it from a
        game event's data."""
        return bool(self.hard_mode or self.boss_game)


def bot_hosted_clause() -> sa.ColumnElement[bool]:
    """`Game.bot_hosted` as a SQL condition."""
    return sa.or_(Game.hard_mode.is_(True), Game.boss_game.is_(True))
