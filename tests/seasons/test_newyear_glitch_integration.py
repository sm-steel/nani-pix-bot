from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from nani_pix_bot.jobs import all_nighter_post, season_posts
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import CurrencyReason, GameStatus, OutboxKind, SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.newyear_glitches import RUN_ID, WINTER_STYLE, GlitchKey
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services.cards import SeasonBanner, render_season_banner
from nani_pix_bot.services.game import state
from nani_pix_bot.services.seasons import (
    event_day,
    gate,
    glitch_games,
    lifecycle,
    sleepy_glitch,
    styles,
)

MIDNIGHT = datetime(2026, 12, 31, 21, tzinfo=UTC)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_activation_respects_a_shortened_all_nighter_before_the_boundary_job(
    session, untagged_game, monkeypatch, set_group_tz, offset
) -> None:
    set_group_tz("Europe/Moscow")
    cutoff = MIDNIGHT + timedelta(hours=12)
    season = SeasonSchedule(
        run_id=RUN_ID,
        start_at=MIDNIGHT - timedelta(days=6),
        end_at=cutoff,
        status=SeasonStatus.ACTIVE,
        created_by=untagged_game.starter_id,
    )
    session.add(season)
    at = cutoff + timedelta(seconds=offset)
    monkeypatch.setattr(state, "datetime", Mock(now=Mock(return_value=at)))
    pick = sleepy_glitch.Glitch(GlitchKey.MICROSLEEP, 41)
    roll = Mock(return_value=pick)
    monkeypatch.setattr(sleepy_glitch, "roll", roll)
    untagged_game.status = GameStatus.SETUP
    game_service.activate_game(session, untagged_game)

    before_end = offset < 0
    assert season.status == SeasonStatus.ACTIVE
    assert event_day.is_event_day(session, at) is before_end
    assert untagged_game.season_id == (season.id if before_end else None)
    assert untagged_game.event_day is before_end
    assert glitch_games.stored(untagged_game) == (pick if before_end else None)
    assert roll.call_count == int(before_end)


def test_registered_new_year_applies_the_all_nighter(
    session, untagged_game, monkeypatch, set_group_tz
) -> None:
    set_group_tz("Europe/Moscow")
    run = registry.get(RUN_ID)
    assert run is not None
    event = run.event_day
    assert event is not None
    assert (event.month, event.day, event.all_haunted, event.coin_multiplier) == (1, 1, False, 3)
    assert event.gate is None
    season = SeasonSchedule(
        run_id=run.run_id,
        start_at=MIDNIGHT - timedelta(days=6),
        end_at=MIDNIGHT + timedelta(days=10),
        status=SeasonStatus.SCHEDULED,
        created_by=untagged_game.starter_id,
    )
    session.add(season)
    lifecycle.advance(session, MIDNIGHT)

    pick = sleepy_glitch.Glitch(GlitchKey.BROKEN_PROJECTOR, 717)
    roll = Mock(return_value=pick)
    monkeypatch.setattr(sleepy_glitch, "roll", roll)
    monkeypatch.setattr(state, "datetime", Mock(now=Mock(return_value=MIDNIGHT)))
    untagged_game.status = GameStatus.SETUP
    game_service.activate_game(session, untagged_game)
    assert roll.call_args.kwargs == {"forced": True}
    assert glitch_games.stored(untagged_game) == pick
    assert styles.style_for(session, untagged_game) == WINTER_STYLE
    assert gate.active_gate(session, MIDNIGHT) is None

    game_service.force_unsolved(untagged_game, cause="timeout")
    transfers = select(CurrencyTransfer).where(
        CurrencyTransfer.season_id == season.id,
        CurrencyTransfer.to_player_id == untagged_game.starter_id,
    )
    paid = {row.reason: row.amount for row in session.scalars(transfers)}
    objective = next(goal for goal in run.objectives if goal.key == "roll_call")
    assert paid == {
        CurrencyReason.SEASON_HOST: 3 * run.coins.host_unsolved,
        CurrencyReason.SEASON_OBJECTIVE: objective.coins,
    }


def test_greeting_is_illustrated_with_the_shipped_mascot_before_key_art(monkeypatch) -> None:
    run = registry.get(RUN_ID)
    assert run is not None
    assert run.event_day is not None
    monkeypatch.setattr(all_nighter_post, "season_background", lambda _id: None)
    row = AnnouncementOutbox(id=1, kind=OutboxKind.EVENT_DAY_START, payload={})
    for lang in ("EN", "RU"):
        greeting = all_nighter_post.render(row, run, run.event_day, lang, "Europe/Moscow")
        assert isinstance(greeting.card, SeasonBanner)
        assert greeting.card.stamp is not None
        assert render_season_banner(greeting.card).startswith(b"\x89PNG")


def test_registered_run_queues_one_greeting_on_the_local_boundary(session, set_group_tz) -> None:
    set_group_tz("Europe/Moscow")
    session.add(
        SeasonSchedule(
            run_id=RUN_ID,
            start_at=MIDNIGHT - timedelta(days=6),
            end_at=MIDNIGHT + timedelta(days=10),
            status=SeasonStatus.ACTIVE,
            created_by=9,
        )
    )
    lifecycle.advance(session, MIDNIGHT)
    lifecycle.advance(session, MIDNIGHT)
    stmt = select(AnnouncementOutbox).where(AnnouncementOutbox.kind == OutboxKind.EVENT_DAY_START)
    greeting = session.scalars(stmt).one()
    post = season_posts.RENDERERS[OutboxKind.EVENT_DAY_START](session, greeting, "EN")
    assert post is not None
    assert "Welcome to New Year's All-Nighter!" in post.text
