from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nani_pix_bot.models.achievement import AchievementGrant
from nani_pix_bot.models.enums import OutboxKind, SeasonStatus
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule, SeasonXp
from nani_pix_bot.services.achievements import engine, newyear, newyear_actions, outbox, rewards
from nani_pix_bot.services.achievements.newyear import Action
from nani_pix_bot.services.achievements.newyear_catalogue import SLOTS
from nani_pix_bot.services.achievements.newyear_progress import Evidence
from nani_pix_bot.services.economy import config

_START = datetime(2026, 12, 26, tzinfo=UTC)
_END = _START + timedelta(days=16)
_GAMEPLAY_SHOWCASES = {
    "nail_biter",
    "sharp_eyes",
    "first_walk",
    "best_buddies",
    "housewarming",
    "club_patron",
}
_ZERO_PAYOUT_CATEGORIES = {"friendship", "gifts", "new_year"}

_DERIVED: dict[str, tuple[int, Evidence]] = {
    "snack_break": (10, {"marathon_runner": ["10"]}),
    "front_row": (25, {"marathon_runner": ["25"]}),
    "overtime": (81, {"marathon_runner": ["81"]}),
    "all_nighter": (80, {"marathon_runner": ["2"]}),
    "post_credits": (125, {"marathon_runner": ["125"]}),
    "the_real_ending": (150, {"marathon_runner": ["2"]}),
    "back_to_back": (4, {"_wins": ["3", "4"]}),
    "plot_twist": (4, {"club_host": ["3"], "_wins": ["4"]}),
    "perfect_timing": (2, {"club_regular": ["2026-12-31", "2027-01-01"]}),
    "lucky_dream": (2, {"_great_blessing_days": ["2027-01-01"], "_dream_win_days": ["2027-01-01"]}),
    "return_to_sender": (0, {"gift_exchange": ["2"], "_gift_senders": ["2"]}),
}


@pytest.fixture
def season(session):
    row = SeasonSchedule(
        run_id="newyear_1", start_at=_START, end_at=_END, status=SeasonStatus.ACTIVE, created_by=1
    )
    session.add_all([row, Player(telegram_user_id=1), Player(telegram_user_id=2)])
    session.flush()
    return row


def _record(session, season, identifier, facts, ordinal=None):
    action = Action(season.id, "game", identifier, game_ordinal=ordinal)
    return newyear.record_action(session, action, {1: facts})


@pytest.mark.parametrize(
    ("slot", "tier", "threshold"),
    [(slot, i, limit) for slot in SLOTS for i, limit in enumerate(slot.definition.tiers, 1)],
    ids=[f"{slot.key}-{i}" for slot in SLOTS for i in range(1, len(slot.definition.tiers) + 1)],
)
def test_every_tier_boundary_and_replay(session, season, slot, tier, threshold):
    ordinal, positive = _DERIVED.get(slot.key, (0, {slot.key: threshold}))
    below = {slot.key: threshold - 1} if slot.key not in _DERIVED else {}
    if slot.key == "perfect_timing":
        below = {"club_regular": ["2026-12-31"]}
    assert all(
        (grant.key, grant.tier) != (slot.definition.key, tier)
        for grant in _record(session, season, "boundary", below)
    )
    new = _record(session, season, "award", positive, ordinal)
    (grant,) = [g for g in new if (g.key, g.tier) == (slot.definition.key, tier)]
    rarity = slot.definition.rarities[tier - 1]
    assert grant.reward == (rewards.reward(session, rarity) if slot.definition.pays_currency else 0)
    assert (grant.transfer_id is not None) == slot.definition.pays_currency
    assert grant.points == rewards.POINTS[rarity]
    if slot.category in {"gameplay", "companions", "rooms"}:
        assert slot.definition.pays_currency == (slot.key in _GAMEPLAY_SHOWCASES)
    if slot.category in _ZERO_PAYOUT_CATEGORIES:
        assert grant.reward == 0
    assert not _record(session, season, "award", positive, ordinal)


def test_default_pixel_budget_and_points(session, season):
    with engine.digest(session, None):
        grants = [
            engine.grant(
                session,
                engine.GrantRequest(1, slot.definition.key, tier, newyear.period_key(season.id)),
            )
            for slot in SLOTS
            for tier in range(1, len(slot.definition.tiers) + 1)
        ]
    assert sum(grant.reward for grant in grants) == 1_650
    assert sum(grant.reward == 0 for grant in grants) == 96
    assert sum(grant.points for grant in grants) == 450


@pytest.mark.achievements
def test_configured_showcase_can_cascade_to_legacy_wallet_achievement(session, season):
    config.set_amount(session, config.EconomyKey.ACHIEVEMENT_SILVER, 510)
    (grant,) = newyear.record_action(
        session, Action(season.id, "room", 22), {1: {"housewarming": 1}}
    )
    assert grant.reward == 510
    assert (
        session.scalar(select(AchievementGrant.key).where(AchievementGrant.key == "pixel_magnate"))
        == "pixel_magnate"
    )
    [digest] = [row for row in outbox.pending(session, 20) if row.kind == OutboxKind.NY27_UNLOCKS]
    assert digest.payload["grant_ids"][0] == grant.id
    assert len(digest.payload["grant_ids"]) == 2


def test_after_close_gift_stays_in_original_schedule(session, season):
    season.status = SeasonStatus.ENDED
    session.flush()
    other = SeasonSchedule(
        run_id="yokai_1", start_at=_START, end_at=_END, status=SeasonStatus.ACTIVE, created_by=1
    )
    session.add(other)
    session.flush()
    evidence = {1: newyear_actions.gift_opened()}
    assert not newyear.record_action(session, Action(other.id, "gift_open", 99), evidence)
    assert not newyear.record_action(session, Action(season.id, "room", 43), evidence)
    action = Action(season.id, "gift_open", 99)
    (gift,) = newyear.record_action(session, action, evidence)
    assert gift.key == "newyear_1.first_surprise"
    assert gift.period_key == newyear.period_key(season.id)
    assert not newyear.record_action(session, action, evidence)
    assert not session.scalars(select(SeasonXp)).all()


def test_reciprocal_gift_awards_both_players_in_one_action(session, season):
    def send(gift_id, sender, receiver):
        return newyear.record_action(
            session,
            Action(season.id, "gift_send", gift_id),
            newyear_actions.gift_sent(sender, receiver, gift_id),
        )

    send(1, 1, 2)
    grants = send(2, 2, 1)
    assert {grant.player_id for grant in grants if grant.key == "newyear_1.return_to_sender"} == {
        1,
        2,
    }
    assert not send(2, 2, 1)
    rows = outbox.pending(session, 20)
    assert len(rows) == 2
    assert rows[-1].payload["grant_ids"] == [grant.id for grant in grants]
