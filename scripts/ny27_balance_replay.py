"""Replay synthetic activations, completions and optional player actions."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from random import Random

from .ny27_balance_achievements import mark
from .ny27_balance_game import Game
from .ny27_balance_player import Player
from .ny27_balance_rules import (
    CATCH_UP,
    END,
    MILESTONES,
    NEW_YEAR,
    PERSONAL_CARDS,
    START,
)

GIFT_POOL = tuple(
    f"{category}_{index}"
    for category, count in (
        ("decor", 4),
        ("accessory", 4),
        ("postcard", 4),
        ("flair", 2),
        ("reaction", 2),
    )
    for index in range(count)
)


@dataclass
class Replay:
    """Settle an ordered game trace with a local random stream and no runtime I/O."""

    rng: Random
    premium: bool = False
    players: dict[int, Player] = field(default_factory=dict)
    inbox: dict[int, list[int]] = field(default_factory=dict)
    ordinal: int = 0
    day: date = START
    closed: bool = False

    @property
    def shared_sets(self) -> int:
        """Return shared album sets available on the current Moscow date."""
        natural = sum(self.ordinal >= threshold for threshold in MILESTONES[:6])
        if self.day >= CATCH_UP:
            return 6
        return natural if self.day >= NEW_YEAR else min(natural, 5)

    def advance(self, day: date) -> None:
        """Release banked shared progress and catch-up on the Moscow calendar."""
        if day < self.day or self.closed:
            raise ValueError("replay day must advance before finalization")
        previous = self.shared_sets
        self.day = day
        if self.shared_sets != previous:
            self._sync_album(self.players)

    def _sync_album(self, participants: Iterable[int]) -> None:
        for pid in participants:
            player = self.players[pid]
            player.update_album(self.shared_sets)
            _settle(player)

    def complete(self, game: Game) -> None:
        """Settle a natural ordinal and snapshot the pets equipped before gameplay."""
        if game.activated < self.day:
            raise ValueError("game activation precedes the replay day")
        self.advance(game.activated)
        active = {
            pid: self.players[pid].active_pet for pid in game.participants if pid in self.players
        }
        self.advance(game.completed)
        previous = self.shared_sets
        self.ordinal += 1
        for pid in sorted(game.participants):
            self.players.setdefault(pid, Player(premium=self.premium))
        shares = {pid for pid in game.clue_sharers if self.players[pid].share_clue()}
        for pid in sorted(game.participants):
            self._credit_game(pid, game, active.get(pid), shares)
        if self.ordinal == 80:
            for player in self.players.values():
                player.flags.add("all_nighter")
                player.income["natural_80"] += 80
        if self.ordinal == 150:
            for player in self.players.values():
                player.flags.add("real_ending")
        if self.shared_sets != previous or self.ordinal in (80, 150):
            self._sync_album(self.players)
        else:
            self._sync_album(game.participants)

    def _credit_game(self, pid: int, game: Game, pet: str | None, shares: set[int]) -> None:
        player = self.players[pid]
        hosted, won = pid == game.host, pid == game.winner
        player.credit("games", game.reward(pid))
        player.games.append(self.ordinal)
        player.days.add(game.completed)
        self._game_flags(pid, game, pet)
        if won:
            mark(
                player.flags,
                {
                    "no_spoilers": game.glitch is not None and pid not in game.clue_buyers,
                    "solo_act": pid not in game.wrong_guessers,
                    "power_of_friendship": bool(shares - {pid}),
                },
            )
        player.hosts += hosted
        player.last_host = self.ordinal if hosted else player.last_host
        player.add_friendship(
            (won, hosted or len(game.guessers) >= 3, won and game.stage in (1, 2), pid in shares)
        )
        if pet is not None:
            player.bonds[pet] += 1
        available = sorted(set(range(PERSONAL_CARDS)) - player.personal)
        drops = 2 if CATCH_UP <= game.completed < END else 1
        player.personal.update(self.rng.sample(available, min(drops, len(available))))

    def _game_flags(self, pid: int, game: Game, pet: str | None) -> None:
        player = self.players[pid]
        mark(
            player.flags,
            {
                "snack_break": self.ordinal <= 10,
                "front_row": self.ordinal == 25,
                "overtime": self.ordinal > 80,
                "post_credits": self.ordinal in (100, 125),
                "full_house": pid == game.host and len(game.guessers) >= 4,
                "first_walk": pet is not None,
                "pixel_twins": pet == "glitch" and game.glitch is not None,
                "new_calendar": NEW_YEAR in player.days,
                "perfect_timing": {NEW_YEAR - timedelta(days=1), NEW_YEAR} <= player.days,
            },
        )
        if game.glitch:
            player.glitches_seen.add(game.glitch)
        if pid == game.winner:
            self._win_flags(player, game, pet)

    def _win_flags(self, player: Player, game: Game, pet: str | None) -> None:
        player.wins += 1
        player.early_wins += game.stage in (1, 2)
        if game.glitch:
            player.glitch_wins[game.glitch] += 1
        else:
            player.normal_stages.add(game.stage)
        mark(
            player.flags,
            {
                "color_theory": game.glitch == "dream_sequence",
                "tech_support": game.glitch == "broken_projector",
                "master_tuner": len(player.glitch_wins) == 4,
                "five_more_minutes": game.glitch == "microsleep" and game.stage == 5,
                "wrong_anime_right_answer": game.glitch == "wrong_channel" and game.stage == 1,
                "nail_biter": game.stage == 5,
                "back_to_back": player.last_win > 0 and player.last_win == self.ordinal - 1,
                "sharp_eyes": len(player.normal_stages) == 5,
                "plot_twist": player.last_host > 0 and player.last_host == self.ordinal - 1,
                "snow_day": pet == "yuki" and game.glitch == "microsleep",
            },
        )
        if game.glitch == "dream_sequence":
            player.dream_wins.add(game.completed)
        player.last_win = self.ordinal

    def close(self) -> None:
        """Freeze final rank awards, including all positive ties."""
        self.advance(max(self.day, END))
        for trophy, values in (
            ("midnight_champion", {pid: p.xp for pid, p in self.players.items()}),
            ("engraved_remote", {pid: p.early_wins for pid, p in self.players.items()}),
            ("engraved_giver", {pid: len(p.tips) for pid, p in self.players.items()}),
            ("engraved_host", {pid: p.hosts for pid, p in self.players.items()}),
        ):
            best = max(values.values(), default=0)
            for pid, value in values.items():
                if value == best and value > 0:
                    self.players[pid].trophies.add(trophy)
        self.closed = True

    def send_gift(self, sender: int, recipient: int) -> bool:
        """Bind one earned envelope to another participant."""
        player = self.players[sender]
        if sender == recipient or recipient not in self.players:
            return False
        if player.envelopes <= player.gifts_sent.total():
            return False
        player.gifts_sent[recipient] += 1
        self.inbox.setdefault(recipient, []).append(sender)
        mark(player.flags, {"gift_courier": player.gifts_sent.total() >= 3})
        other = self.players[recipient]
        if sender in other.gifts_sent:
            player.flags.add("return_to_sender")
            other.flags.add("return_to_sender")
        return True

    def open_gift(self, recipient: int) -> str | None:
        """Open one bound envelope and award an unowned prize or an exhaustion reward."""
        pending = self.inbox.get(recipient)
        if not pending:
            return None
        pending.pop(0)
        player = self.players[recipient]
        player.gifts_opened += 1
        player.flags.add("first_surprise")
        available = sorted(set(GIFT_POOL) - player.gift_prizes)
        if available:
            prize = self.rng.choice(available)
            player.gift_prizes.add(prize)
            return prize
        if self.closed or self.day >= END:
            return f"souvenir_{player.gifts_opened}"
        player.income["gift_fallback"] += 30
        return "coins"

    def visit_room(self, visitor: int, owner: int) -> None:
        """Record a visit to another participant's room."""
        self._record_social_action(self.players[visitor].visits, visitor, owner)

    def record_tip(self, sender: int, recipient: int) -> None:
        """Record a settled tip without modeling the separate base Pixel wallet."""
        self._record_social_action(self.players[sender].tips, sender, recipient)

    def _record_social_action(self, recipients: set[int], actor: int, target: int) -> None:
        if not self.closed and actor != target and target in self.players:
            recipients.add(target)


def _settle(player: Player) -> None:
    player.settle_objectives()
    player.settle_collectibles()
