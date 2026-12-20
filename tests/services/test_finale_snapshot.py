from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from nani_pix_bot.models.cosmetics import EquippedItem, OwnedItem
from nani_pix_bot.models.enums import CosmeticSlot, GameStatus, ItemSource, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import (
    SeasonGameCompletion,
    SeasonGameParticipant,
    SeasonSnapshot,
)
from nani_pix_bot.services.seasons import finale, lifecycle, progress

END = datetime(2027, 1, 10, 21, tzinfo=UTC)


def test_finale_waits_for_late_group_game_and_freezes_one_card_per_participant(session):
    season = SeasonSchedule(
        id=1,
        run_id="newyear_1",
        status=SeasonStatus.CLOSING,
        created_by=7,
        start_at=END - timedelta(days=14),
        end_at=END,
    )
    game = Game(id=4, starter_id=7, status=GameStatus.ACTIVE, season_id=1)
    session.add_all(
        [
            season,
            game,
            Player(telegram_user_id=7, first_name="Before"),
            Player(telegram_user_id=8, username="guest"),
            Player(telegram_user_id=9),
        ]
    )
    assert lifecycle.advance(session, END) == []
    assert finale.snapshot_for_player(session, 1, 7) is None

    game.status = GameStatus.WON
    game.winner_id = 8
    closed_at = END + timedelta(hours=1)
    game.ended_at = closed_at
    session.add_all(
        [
            SeasonGameCompletion(season_id=1, game_id=4, ordinal=1, completed_at=closed_at),
            SeasonGameParticipant(season_id=1, game_id=4, player_id=7, hosted=True),
            SeasonGameParticipant(season_id=1, game_id=4, player_id=8, hosted=False),
            EquippedItem(
                player_id=7,
                slot=CosmeticSlot.MASCOT_COSTUME,
                item_id="newyear_1/mascot_costume.winter_kotatsu",
            ),
            OwnedItem(
                player_id=7,
                season_id=1,
                source=ItemSource.TROPHY,
                item_id="newyear_1/trophy.marathon_medal",
            ),
        ]
    )
    progress.save_progress(
        session,
        7,
        "equipment",
        "companion",
        {"item_id": "newyear_1/companion.mochi", "accessory": "bow"},
    )
    progress.save_progress(session, 7, "friendship", "club", {"rei": 13, "hina": 13})
    assert lifecycle.advance(session, closed_at)[0].status == SeasonStatus.ENDED
    postcard = finale.snapshot_for_player(session, 1, 7)
    guest = finale.snapshot_for_player(session, 1, 8)
    assert postcard is not None
    assert guest is not None
    assert (postcard["played"], postcard["hosted"], postcard["won"]) == (1, 1, 0)
    assert (guest["played"], guest["hosted"], guest["won"]) == (1, 0, 1)
    assert postcard["friend"] == "hina"
    assert postcard["companion"]["item_id"] == "newyear_1/companion.mochi"
    assert postcard["equipped"]["mascot_costume"].endswith("winter_kotatsu")
    keepsake = session.scalar(
        select(OwnedItem).where(
            OwnedItem.player_id == 7,
            OwnedItem.season_id == season.id,
            OwnedItem.item_id == postcard["keepsake"],
        )
    )
    assert keepsake is not None
    assert keepsake.source in (ItemSource.TROPHY, ItemSource.FRIENDSHIP, ItemSource.ALBUM)
    assert keepsake.item_id.startswith(
        ("newyear_1/trophy.", "newyear_1/portrait.", "newyear_1/album_card.")
    )
    assert guest["companion"] == {}
    assert finale.snapshot_for_player(session, 1, 9) is None

    player = session.scalar(select(Player).where(Player.telegram_user_id == 7))
    assert player is not None
    player.first_name = "After"
    progress.save_progress(session, 7, "equipment", "companion", {"item_id": None})
    progress.save_progress(session, 7, "friendship", "club", {"souta": 100})
    finale.freeze_postcards(session, season)
    assert lifecycle.advance(session, closed_at) == []
    assert finale.snapshot_for_player(session, 1, 7) == postcard
    assert postcard["name"] == "Before"
    keys = select(SeasonSnapshot.key).where(
        SeasonSnapshot.season_id == season.id, SeasonSnapshot.kind == "finale_postcard"
    )
    assert set(session.scalars(keys)) == {"7", "8"}
