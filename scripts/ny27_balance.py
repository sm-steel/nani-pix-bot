"""Compare New Year season pacing across historical aggregate and synthetic runs.

Run with: mise exec -- uv run --locked python -m scripts.ny27_balance
"""

import argparse
import json
from collections import Counter
from math import ceil

from .ny27_balance_achievements import ALL_UNLOCKS, SHOWCASES
from .ny27_balance_player import Player
from .ny27_balance_rules import (
    CHARACTERS,
    END_AT,
    FRIENDSHIP,
    MILESTONES,
    MOSCOW,
    NEW_YEAR,
    PETS,
    PREMIUM_PRICE,
    SHOP,
    START_AT,
)
from .ny27_balance_scenarios import (
    ATTENDANCE,
    CLUE_SHARE_RATE,
    GIFT_SEND_RATE,
    HUMAN_HOST_RATE,
    SCENARIOS,
    SOLVE_RATE,
    STAGE_WEIGHTS,
    Scenario,
    generate_games,
    simulate,
)

TROPHIES = (
    "golden_remote",
    "crystal_snow_globe",
    "platinum_mandarin",
    "last_cup_noodles",
    "broken_projector",
    "golden_kotatsu",
    "animation_archive",
    "companion_keeper",
    "marathon_medal",
    "midnight_champion",
    "true_ending_crystal",
    "new_year_memorial",
    "engraved_remote",
    "engraved_giver",
    "engraved_host",
    *(f"bond_{pet}" for pet in PETS),
)


def _measures(player: Player) -> dict[str, int]:
    coin_income = player.income.total()
    conversion = player.coins // 2
    pass_pixels = 100 if player.premium and player.tier >= 9 else 0
    premium_cost = PREMIUM_PRICE if player.premium else 0
    return {
        "participations": len(player.games),
        "xp": player.xp,
        "pass_tier": player.tier,
        "coin_income": coin_income,
        "coins_spent": player.spent,
        "coins_before_conversion": player.coins,
        "conversion_pixels": conversion,
        "pass_pixels": pass_pixels,
        "net_pass_and_conversion_pixels": conversion + pass_pixels - premium_cost,
        "shop_cosmetics_bought": sum(
            count for key, count in player.purchases.items() if SHOP[key].category == "cosmetic"
        ),
        "festive_kimono_affordable_before_spending": int(coin_income >= SHOP["costume"].price),
        "cards": player.cards,
        "personal_cards": len(player.personal),
        "sets": len(player.sets),
        "gifts_earned": player.envelopes,
        "gifts_sent": player.gifts_sent.total(),
        "gifts_opened": player.gifts_opened,
        "pets": len(player.pets),
        "highest_bond_level": player.highest_bond_level,
        "objectives": len(player.objectives),
        "trophies": len(player.trophies),
        **{
            f"friendship_{character}": sum(value >= mark for mark in FRIENDSHIP)
            for character, value in zip(CHARACTERS, player.friendship, strict=True)
        },
    }


def _quantiles(values: list[int]) -> dict[str, int]:
    ordered = sorted(values)
    if not ordered:
        return {}
    return {
        "min": ordered[0],
        "p10": ordered[ceil(len(ordered) * 0.1) - 1],
        "p50": ordered[ceil(len(ordered) * 0.5) - 1],
        "p90": ordered[ceil(len(ordered) * 0.9) - 1],
        "max": ordered[-1],
    }


def _summarize(players: list[Player]) -> dict:
    measures: dict[str, list[int]] = {}
    trophies: Counter[str] = Counter()
    unlocks: Counter[str] = Counter()
    coins: Counter[str] = Counter()
    for player in players:
        trophies.update(player.trophies)
        unlocks.update(player.unlocks())
        coins.update(player.income)
        for key, value in _measures(player).items():
            measures.setdefault(key, []).append(value)
    return {
        "participant_runs": len(players),
        "percentiles": {key: _quantiles(values) for key, values in measures.items()},
        "total_coins_by_source": dict(coins),
        "trophy_recipient_counts": {key: trophies[key] for key in TROPHIES},
        "showcase_recipient_counts": {key: unlocks[key] for key in sorted(SHOWCASES)},
        "achievement_recipient_counts": {key: unlocks[key] for key in sorted(ALL_UNLOCKS)},
    }


def _compare(scenario: Scenario, seed: int, trials: int) -> dict:
    dates = scenario.dates()
    normal_rows: list[Player] = []
    premium_rows: list[Player] = []
    net_delta: list[int] = []
    shop_delta: list[int] = []
    for sample_seed in range(seed, seed + trials):
        games = generate_games(scenario, sample_seed)
        normal = simulate(games, sample_seed, premium=False).players
        premium = simulate(games, sample_seed, premium=True).players
        normal_rows.extend(normal.values())
        premium_rows.extend(premium.values())
        for pid in normal:
            baseline, upgraded = _measures(normal[pid]), _measures(premium[pid])
            net_key = "net_pass_and_conversion_pixels"
            shop_key = "shop_cosmetics_bought"
            net_delta.append(upgraded[net_key] - baseline[net_key])
            shop_delta.append(upgraded[shop_key] - baseline[shop_key])
    return {
        "input": {
            "provenance": "observed_aggregate_only" if scenario.observed else "synthetic",
            "cumulative_moscow_day_counts": scenario.cumulative,
            "all_nighter_games": dates.count(NEW_YEAR),
        },
        "natural_crossings_on_new_year_calendar": {
            games: dates[games - 1].isoformat() for games in MILESTONES[1:] if games <= len(dates)
        },
        "normal": _summarize(normal_rows),
        "premium": _summarize(premium_rows),
        "premium_minus_normal": {
            "net_pass_and_conversion_pixels": _quantiles(net_delta),
            "shop_cosmetics_bought": _quantiles(shop_delta),
        },
    }


def report(cases: tuple[str, ...], seed: int, trials: int) -> dict:
    """Build a reproducible aggregate report over paired synthetic pass arms."""
    if trials < 1:
        raise ValueError("trials must be positive")
    return {
        "seed": seed,
        "trials_per_case": trials,
        "model": {
            "run": "newyear_1",
            "calendar": MOSCOW.key,
            "window": {
                "starts_at": START_AT.isoformat(),
                "ends_at_exclusive": END_AT.isoformat(),
            },
            "synthetic_guess_probabilities": ATTENDANCE,
            "human_host_probability": HUMAN_HOST_RATE,
            "solve_probability_when_guessed": SOLVE_RATE,
            "winning_stage_weights": STAGE_WEIGHTS,
            "clue_share_attempt_probability_per_guesser": CLUE_SHARE_RATE,
            "gift_send_attempt_probability_per_participation": GIFT_SEND_RATE,
            "policy": [
                "Project observed daily counts from the opening date with no added games.",
                "Spread fixed synthetic totals over open hours, including the half-day opening.",
                "Replay each synthetic game trace with normal and prepaid Premium from the start.",
                "Draw fortunes and buy cheapest available cosmetics on each active day.",
                "Equip Mochi, keep it active and save a room on first participation.",
                "Open sent gifts immediately.",
                "Treat reachability through other play styles as a separate fixture check.",
                "Exclude base game and showcase Pixel payouts from the net pass comparison.",
            ],
        },
        "cases": {key: _compare(SCENARIOS[key], seed, trials) for key in cases},
    }


def main() -> None:
    """Print the aggregate report as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=SCENARIOS, help="Select a pacing case.")
    parser.add_argument("--seed", type=int, default=539, help="Set the first trial seed.")
    parser.add_argument("--trials", type=int, default=100, help="Set the trials per case.")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("trials must be positive")
    print(
        json.dumps(
            report(tuple(args.case or SCENARIOS), args.seed, args.trials), indent=2, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
