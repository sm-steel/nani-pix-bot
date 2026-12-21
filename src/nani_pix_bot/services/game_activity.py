"""Human actions recorded against a single game, independent of its rewards."""

from sqlalchemy import or_, select, true
from sqlalchemy.orm import Session

from nani_pix_bot.models.clue_purchase import CluePurchase
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import CurrencyReason, EventType
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.game_vote import GameVote
from nani_pix_bot.models.pass_vote import PassVote


def guessers(session: Session, game: Game) -> set[int]:
    """Count actual guessers separately from other participants."""
    stmt = select(GameGuess.player_id).where(GameGuess.game_id == game.id)
    ids = set(session.scalars(stmt.with_for_update()))
    if game.bot_hosted:
        ids.discard(game.starter_id)
    return ids


_ACTIONS = (
    (GameGuess.game_id, GameGuess.player_id, true()),
    (CluePurchase.game_id, CluePurchase.player_id, true()),
    (EventLog.game_id, EventLog.actor_id, EventLog.event_type == EventType.CLUE_SHARED),
    (GameVote.game_id, GameVote.voter_id, true()),
    (PassVote.game_id, PassVote.player_id, true()),
    (
        CurrencyTransfer.game_id,
        CurrencyTransfer.from_player_id,
        CurrencyTransfer.reason.in_((CurrencyReason.BOUNTY, CurrencyReason.SHARPEN)),
    ),
)


def acted_in_game(player_id: int):
    """Correlate player actions with an outer Game query."""
    return or_(
        *(
            select(actor).where(game_id == Game.id, actor == player_id, condition).exists()
            for game_id, actor, condition in _ACTIONS
        )
    )


def participants(session: Session, game: Game) -> set[int]:
    """Collect successful actions once per player, excluding automatic payouts."""
    ids: set[int] = set()
    for game_id, actor, condition in _ACTIONS:
        query = select(actor).where(game_id == game.id, condition)
        ids.update(pid for pid in session.scalars(query.with_for_update()) if pid is not None)
    if game.bot_hosted:
        ids.discard(game.starter_id)
    else:
        ids.add(game.starter_id)
    return ids
