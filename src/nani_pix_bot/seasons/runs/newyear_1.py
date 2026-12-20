"""One More Episode!, the New Year anime club marathon."""

from nani_pix_bot.models.enums import ConsumableKind, CosmeticSlot
from nani_pix_bot.seasons.definition import (
    CoinTable,
    Goal,
    GoalKind,
    Objective,
    Reward,
    SeasonRun,
    SnapshotGoalKind,
    Tier,
    XpTable,
)
from nani_pix_bot.seasons.mechanics import EventDay, OmikujiKind, OmikujiOutcome, Palette
from nani_pix_bot.seasons.newyear_catalogue import PASS_ITEMS, SHOP, SHOP_ITEMS, names
from nani_pix_bot.seasons.newyear_story import STORY_CONTENT, STORY_ITEMS
from nani_pix_bot.seasons.ny27_social_items import social_items
from nani_pix_bot.services.ny27_gifts import gift_items
from nani_pix_bot.services.ny27_trophies import trophy_items
from nani_pix_bot.services.rooms.catalogue import inventory_items as room_items

_STORY_KEYS = {item.key for item in STORY_ITEMS}
_CABINET_ONLY = tuple(item for item in trophy_items() if item.key not in _STORY_KEYS)
_ITEMS = PASS_ITEMS + SHOP_ITEMS + STORY_ITEMS + social_items() + gift_items() + _CABINET_ONLY
_REGISTERED_KEYS = {item.key for item in _ITEMS}
_ROOM_ONLY = tuple(
    item for item in room_items(CosmeticSlot.ROOM_FURNITURE) if item.key not in _REGISTERED_KEYS
)

TIERS = (
    Tier(15, Reward.item("name_flair.mandarin"), Reward.item("mascot_costume.magical_girl")),
    Tier(35, Reward.coins(50), Reward.item("profile_banner.winter_clubroom")),
    Tier(60, Reward.clue_ticket(), Reward.item("mascot_costume.sleepy_cat")),
    Tier(90, Reward.item("guess_reaction.sleepy"), Reward.item("win_effect.sparkling_soda")),
    Tier(120, Reward.item("host_frame.midnight_snack"), Reward.item("mascot_costume.detective")),
    Tier(155, Reward.item("win_effect.snowfall"), Reward.coins(80)),
    Tier(
        195, Reward.item("mascot_costume.pajama_party"), Reward.item("mascot_costume.mecha_pilot")
    ),
    Tier(235, Reward.item("profile_banner.rooftop"), Reward.item("host_transition.channel_switch")),
    Tier(280, Reward.coins(80), Reward.currency(100)),
    Tier(330, Reward.item("host_frame.vhs"), Reward.stamp_plus()),
    Tier(390, Reward.item("title.one_more_episode"), Reward.item("mascot_costume.new_year_idol")),
    Tier(450, Reward.stamp(), Reward.item("win_effect.midnight_fireworks")),
)

OBJECTIVES = (
    Objective(
        "roll_call",
        names("Roll Call", "Перекличка"),
        Goal(SnapshotGoalKind.COMPLETED_PARTICIPATIONS, 1),
        15,
        15,
    ),
    Objective(
        "tonights_host",
        names("Tonight's Host", "Ведущий вечера"),
        Goal(SnapshotGoalKind.COMPLETED_HOSTS, 2),
        35,
        30,
    ),
    Objective(
        "opening_theme",
        names("Opening Theme", "Опенинг"),
        Goal(SnapshotGoalKind.EARLY_WINS, 1),
        40,
        35,
    ),
    Objective(
        "snack_break",
        names("Snack Break", "Перерыв на перекус"),
        Goal(GoalKind.SHARED_CLUES, 1),
        20,
        20,
    ),
    Objective(
        "wide_awake",
        names("Wide Awake", "Ни в одном глазу"),
        Goal(SnapshotGoalKind.GLITCH_WINS, 1),
        40,
        35,
    ),
    Objective(
        "animation_collector",
        names("Animation Collector", "Коллекционер кадров"),
        Goal(SnapshotGoalKind.ALBUM_CARDS, 12),
        30,
        25,
    ),
    Objective(
        "first_walk",
        names("First Walk", "Первая прогулка"),
        Goal(SnapshotGoalKind.PET_GAMES, 1),
        20,
        15,
    ),
    Objective(
        "move_in", names("Move In", "Новоселье"), Goal(SnapshotGoalKind.ROOM_SAVES, 1), 20, 15
    ),
    Objective(
        "club_friends",
        names("Club Friends", "Друзья по клубу"),
        Goal(SnapshotGoalKind.FRIENDSHIPS, 1),
        30,
        25,
    ),
    Objective(
        "regular_member",
        names("Regular Member", "Завсегдатай клуба"),
        Goal(SnapshotGoalKind.COMPLETED_DAYS, 3),
        35,
        30,
    ),
)

RUN = SeasonRun(
    run_id="newyear_1",
    names=names("One More Episode!", "Ещё одну серию!"),
    xp=XpTable((50, 40, 30, 20, 10), host_solved=15, host_unsolved=5, first_guess=5),
    coins=CoinTable(win=40, host_solved=25, host_unsolved=15, first_guess=15),
    items=_ITEMS + _ROOM_ONLY,
    tiers=TIERS,
    premium_price=300,
    shop=SHOP,
    objectives=OBJECTIVES,
    palette=Palette(ribbon=(49, 42, 102), title_from=(255, 195, 91), title_to=(255, 160, 140)),
    emoji="🎬",
    mascot_costume="winter_kotatsu",
    event_day=EventDay(
        1,
        1,
        names("New Year's All-Nighter", "Новогодняя ночь без сна"),
        coin_multiplier=3,
        all_haunted=False,
    ),
    omikuji=(
        OmikujiOutcome(OmikujiKind.DAIKICHI, 15, 30, ConsumableKind.CLUE_TICKET),
        OmikujiOutcome(OmikujiKind.KICHI, 30, 15),
        OmikujiOutcome(OmikujiKind.SHOKICHI, 35, 5),
        OmikujiOutcome(OmikujiKind.KYO, 20),
    ),
    participant_fortunes=True,
    content=STORY_CONTENT,
    draft=True,
)
