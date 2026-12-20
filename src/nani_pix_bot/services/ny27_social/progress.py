"""Distinct qualifying participations and correction-safe social progression."""

from dataclasses import dataclass
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import EventType, GameStatus, OutboxKind
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import SeasonGameParticipant
from nani_pix_bot.services.achievements import newyear, newyear_social, outbox
from nani_pix_bot.services.events import LoggedEvent
from nani_pix_bot.services.ny27_social import companions, friendship, state
from nani_pix_bot.services.ny27_social.catalogue import FRIENDS, RUN_ID
from nani_pix_bot.services.ny27_social.state import Origin, item_id
from nani_pix_bot.services.seasons import participation
from nani_pix_bot.services.seasons import progress as season_progress
from nani_pix_bot.services.seasons.dispatch import SeasonEvent

_TERMINAL = (EventType.GAME_WON, EventType.GAME_UNSOLVED)
_BOOK = item_id("album_card", "")
_CARD_SETS = tuple(
    frozenset(f"{number:02}" for number in range(start, start + 6)) for start in range(1, 37, 6)
)
_CARD_NUMBERS = frozenset().union(*_CARD_SETS)


@dataclass(frozen=True)
class Participation:
    """End-of-game facts shared by the companion and friendship systems."""

    host_id: int | None
    guessers: set[int]
    winner_id: int | None
    stage: int
    sharers: set[int]
    glitch: str | None = None
    new_year: bool = True


def preferred(facts: Participation, player_id: int) -> set[str]:
    """Get each preferred activity once, in particular Hina's overlapping cases."""
    won = facts.winner_id == player_id
    matches = (
        won,
        facts.host_id == player_id or len(facts.guessers) >= 3,
        won and 1 <= facts.stage <= 2,
        player_id in facts.sharers,
    )
    return {key for key, matched in zip(FRIENDS, matches, strict=True) if matched}


def _facts(session: Session, game: Game, event: LoggedEvent, new_year: bool) -> Participation:
    guessers = set(session.scalars(select(GameGuess.player_id).where(GameGuess.game_id == game.id)))
    if game.bot_hosted:
        guessers.discard(game.starter_id)
    sharers = session.scalars(
        select(EventLog.actor_id).where(
            EventLog.game_id == game.id, EventLog.event_type == EventType.CLUE_SHARED
        )
    )
    return Participation(
        None if game.bot_hosted else game.starter_id,
        guessers,
        event.actor_id if event.event_type is EventType.GAME_WON else None,
        event.data.get("stage", 0),
        {pid for pid in sharers if pid is not None},
        game.glitch_key,
        new_year,
    )


@dataclass(frozen=True)
class Credit:
    """New entitlements relative to this player's previous credit for the game."""

    played: bool
    glitch_win: bool
    preferences: set[str]


def _credit(
    session: Session,
    player_id: int,
    origin: Origin,
    facts: Participation,
    pet: str | None,
) -> tuple[tuple[str, ...], tuple[tuple[str, int], ...]]:
    state.lock_player(session, player_id)
    key = str(origin.game_id)
    receipt = state.read(session, player_id, "social_game", key, for_update=True)
    previous_preferences = set(receipt.get("preferred", ()))
    liked = preferred(facts, player_id) - previous_preferences if facts.new_year else set()
    delta = Credit(
        not receipt,
        bool(
            facts.new_year
            and facts.glitch
            and player_id == facts.winner_id
            and not receipt.get("win")
        ),
        liked,
    )
    if not (delta.played or delta.glitch_win or delta.preferences):
        return (), ()
    preferences = sorted(previous_preferences | delta.preferences)
    state.store(
        session,
        player_id,
        "social_game",
        key,
        {
            "companion": receipt.get("companion", pet),
            "win": receipt.get("win", False) or delta.glitch_win,
            "preferred": preferences,
        },
    )
    season_delta = _season_delta(session, player_id, facts, delta) if facts.new_year else {}
    items = companions.advance(
        session, player_id, origin, pet=pet if delta.played else None, season_delta=season_delta
    )
    levels = (
        friendship.advance(
            session, player_id, origin, base=int(delta.played), preferred=delta.preferences
        )
        if facts.new_year and (delta.played or delta.preferences)
        else ()
    )
    _award_friendship(session, player_id, origin, bool(levels), preferences)
    logger.info(
        "applied social progression {credit}",
        credit=delta,
        recipient_id=player_id,
        game_id=origin.game_id,
        season_id=origin.season_id,
    )
    return items, levels


def _award_friendship(
    session: Session, player_id: int, origin: Origin, crossed: bool, preferences: list[str]
) -> None:
    if origin.season_id is None or not (crossed or len(preferences) >= 3):
        return
    revision = ",".join(preferences)
    action = newyear.Action(
        origin.season_id, "friendship", f"{player_id}/{origin.game_id}/{revision}", origin.game_id
    )
    newyear_social.record_friendship(
        session, action, player_id, friendship.scores(session, player_id), set(preferences)
    )


def _season_delta(
    session: Session, player_id: int, facts: Participation, delta: Credit
) -> dict[str, Any]:
    if not (delta.played or delta.glitch_win):
        return {}
    data = state.read(session, player_id, "companion", RUN_ID, for_update=True)
    twists = set(data.get("twists", ()))
    if delta.played and facts.glitch:
        twists.add(facts.glitch)
    return {
        "played": data.get("played", 0) + delta.played,
        "hosted": data.get("hosted", 0) + (delta.played and facts.host_id == player_id),
        "glitch_wins": data.get("glitch_wins", 0) + delta.glitch_win,
        "twists": sorted(twists),
    }


def _settle(
    session: Session,
    game: Game,
    event: LoggedEvent,
    members: dict[int, str | None],
    new_year: bool,
) -> None:
    facts = _facts(session, game, event, new_year)
    origin = Origin(game.season_id, game.id)
    changes = {}
    for pid, raw_pet in sorted(members.items()):
        pet = companions.key_for(raw_pet)
        if not new_year and pet is None:
            continue
        items, levels = _credit(session, pid, origin, facts, pet)
        if items or levels:
            changes[str(pid)] = {"items": list(items), "levels": [list(entry) for entry in levels]}
    if changes:
        outbox.enqueue_social(session, OutboxKind.SOCIAL_SUMMARY, game.id, changes)


def _tagged_members(session: Session, game: Game) -> dict[int, str | None]:
    columns = select(SeasonGameParticipant.player_id, SeasonGameParticipant.companion_key)
    return dict(
        session.execute(
            columns.where(
                SeasonGameParticipant.season_id == game.season_id,
                SeasonGameParticipant.game_id == game.id,
            )
        )
        .tuples()
        .all()
    )


def on_season_event(session: Session, payload: SeasonEvent) -> None:
    """Settle New Year social progress from Core's authoritative participant IDs."""
    if payload.event.event_type in _TERMINAL or (
        payload.event.event_type is EventType.CLUE_SHARED and payload.game.ended_at is not None
    ):
        _settle(
            session,
            payload.game,
            payload.event,
            _tagged_members(session, payload.game),
            new_year=True,
        )


def on_game_event(session: Session, event: LoggedEvent) -> None:
    """Capture ordinary activations and settle evergreen bonds across all other runs."""
    if event.event_type is EventType.ITEM_GAINED:
        _on_item_gained(session, event)
        return
    if event.game_id is None or event.event_type not in (*_TERMINAL, EventType.GAME_ACTIVATED):
        return
    game = session.get(Game, event.game_id)
    if game is None:
        return
    if event.event_type is EventType.GAME_ACTIVATED:
        if game.season_companions is None:
            participation.capture_companions(session, game)
        return
    season = session.get(SeasonSchedule, game.season_id) if game.season_id is not None else None
    if season is None or season.run_id != RUN_ID:
        _settle_evergreen(session, game, event)


def _settle_evergreen(session: Session, game: Game, event: LoggedEvent) -> None:
    if not game.season_companions or game.status not in (GameStatus.WON, GameStatus.UNSOLVED):
        return
    guessers = set(session.scalars(select(GameGuess.player_id).where(GameGuess.game_id == game.id)))
    if game.bot_hosted:
        guessers.discard(game.starter_id)
    else:
        guessers.add(game.starter_id)
    members = {pid: game.season_companions.get(str(pid)) for pid in guessers}
    _settle(session, game, event, members, new_year=False)


def _on_item_gained(session: Session, event: LoggedEvent) -> None:
    key = event.data.get("item_id", "")
    owner = event.actor_id
    if owner is None or not key.startswith(_BOOK):
        return
    season_id = event.data.get("season_id")
    season = season_progress.lock_season(session, season_id) if isinstance(season_id, int) else None
    if season is None or season.run_id != RUN_ID:
        return
    state.lock_player(session, owner)
    query = (
        select(OwnedItem.item_id)
        .where(
            OwnedItem.player_id == owner,
            OwnedItem.season_id == season.id,
            OwnedItem.item_id.startswith(_BOOK),
        )
        .with_for_update()
    )
    cards = _CARD_NUMBERS.intersection(item.removeprefix(_BOOK) for item in session.scalars(query))
    sets = sum(card_set <= cards for card_set in _CARD_SETS)
    origin = Origin(season.id, event.game_id)
    items = companions.sync_album(session, owner, origin, cards=len(cards), completed_sets=sets)
    if origin.game_id is not None and items:
        outbox.enqueue_social(
            session,
            OutboxKind.SOCIAL_SUMMARY,
            origin.game_id,
            {
                str(owner): {"items": list(items), "levels": []},
            },
        )
