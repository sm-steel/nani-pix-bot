from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.commands import status
from nani_pix_bot.jobs import season_posts
from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import (
    CurrencyReason,
    GameStatus,
    OutboxKind,
    PixelStage,
    SeasonStatus,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons.mechanics import EventDay
from nani_pix_bot.seasons.newyear_glitches import RUN_ID, WINTER_STYLE, GlitchKey
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import mascot
from nani_pix_bot.services.cosmetics import stage
from nani_pix_bot.services.economy import wallet
from nani_pix_bot.services.game import state
from nani_pix_bot.services.seasons import (
    event_day,
    gate,
    glitch_games,
    lifecycle,
    multipliers,
    schedule,
    sleepy_glitch,
    xp,
)

MIDNIGHT = datetime(2026, 12, 31, 21, tzinfo=UTC)
DAY_END = MIDNIGHT + timedelta(days=1)
START = OutboxKind.EVENT_DAY_START
END = OutboxKind.EVENT_DAY_END
PICK = sleepy_glitch.Glitch(GlitchKey.WRONG_CHANNEL, 2**62 + 19)
ALL_NIGHTER = EventDay(
    1,
    1,
    {"EN": "New Year's All-Nighter", "RU": "Новогодняя ночь без сна"},
    coin_multiplier=3,
    all_haunted=False,
)


@pytest.fixture
def newyear(fake_runs):
    run = replace(fake_runs["demo_1"], run_id=RUN_ID, gate=None, style=None, event_day=ALL_NIGHTER)
    fake_runs[RUN_ID] = run
    return run


@pytest.fixture
def newyear_season(session, set_group_tz, newyear):
    set_group_tz("Europe/Moscow")
    season = SeasonSchedule(
        run_id=newyear.run_id,
        start_at=MIDNIGHT - timedelta(days=6),
        end_at=MIDNIGHT + timedelta(days=10),
        status=SeasonStatus.ACTIVE,
        created_by=9,
    )
    session.add(season)
    session.flush()
    return season


def _activate(session, game, monkeypatch, at, *, ordinary_glitch=False):
    rng = Mock(
        randrange=Mock(side_effect=[29 if ordinary_glitch else 99, 3]),
        getrandbits=Mock(return_value=PICK.seed),
    )
    select_glitch = sleepy_glitch.roll
    roll = Mock(side_effect=lambda _rng, *, forced: select_glitch(rng, forced=forced))
    monkeypatch.setattr(sleepy_glitch, "roll", roll)
    monkeypatch.setattr(state, "datetime", Mock(now=Mock(return_value=at)))
    game.status = GameStatus.SETUP
    game_service.activate_game(session, game)
    roll.assert_called_once()
    return roll.call_args.kwargs["forced"]


@pytest.mark.parametrize(
    ("at", "special"),
    [
        (MIDNIGHT - timedelta(minutes=1), False),
        (MIDNIGHT, True),
        (DAY_END - timedelta(minutes=1), True),
        (DAY_END, False),
    ],
)
def test_activation_at_moscow_midnight(
    session, untagged_game, newyear_season, newyear, monkeypatch, at, special
) -> None:
    game = untagged_game
    assert _activate(session, game, monkeypatch, at) is special
    assert game.season_id == newyear_season.id
    assert game.event_day is special
    assert glitch_games.stored(game) == (PICK if special else None)
    assert game.haunt_twist is None
    assert gate.active_gate(session, at) is None
    assert multipliers.coin_multiplier(newyear, game) == (3 if special else 1)


def _screenshot() -> bytes:
    image = Image.new("RGB", (192, 108), "navy")
    ImageDraw.Draw(image).rectangle((20, 20, 70, 50), fill="red")
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.parametrize("stage_id", [PixelStage.STAGE_1, PixelStage.STAGE_5])
def test_status_matches_posted_glitch(
    session, untagged_game, newyear_season, monkeypatch, stage_id
) -> None:
    game = untagged_game
    game.original_image = _screenshot()
    _activate(session, game, monkeypatch, MIDNIGHT)
    game.current_stage = stage_id
    monkeypatch.setattr(mascot, "add_to_png", lambda png, *_args: png)
    repost = status._repost(session, game, DAY_END)
    assert repost is not None
    posted = stage.stage_png(session, game, game.original_image, repost.width)
    assert status._render(repost) == [posted]
    clean = stage.stage_png_with(
        game.original_image,
        repost.width,
        game.pixel_algorithm,
        None,
        stage.SeasonLook(WINTER_STYLE),
    )
    assert (posted == clean) is (stage_id is PixelStage.STAGE_5)
    assert "Wrong Channel" in status.caption(repost.live, "EN")
    assert "\u041d\u0435 тот канал" in status.caption(repost.live, "RU")
    assert "\u00d73" in status.caption(repost.live, "RU")


def test_game_snapshot_survives_reload(session, untagged_game, newyear_season, monkeypatch):
    game = untagged_game
    game.original_image = _screenshot()
    _activate(session, game, monkeypatch, MIDNIGHT)
    game_id = game.id
    before = status._repost(session, game, MIDNIGHT)
    assert before is not None
    image = status._render(before)
    session.commit()
    with Session(session.get_bind()) as restarted:
        reloaded = restarted.get(Game, game_id)
        assert reloaded is not None
        assert reloaded.event_day
        assert glitch_games.stored(reloaded) == PICK
        after = status._repost(restarted, reloaded, DAY_END)
        assert after is not None
    assert status._render(after) == image


@pytest.mark.parametrize("factor", [2, 3])
def test_correction_keeps_the_activation_coin_factor_and_base_xp(
    session, untagged_game, newyear_season, newyear, monkeypatch, factor
) -> None:
    game = untagged_game
    before_midnight = (MIDNIGHT if factor == 2 else DAY_END) - timedelta(minutes=1)
    _activate(session, game, monkeypatch, before_midnight, ordinary_glitch=factor == 2)
    monkeypatch.setattr(state, "datetime", Mock(now=Mock(return_value=DAY_END)))
    game_service.force_unsolved(game, cause="timeout")
    season_id, host, winner = newyear_season.id, game.starter_id, 1
    before = wallet.balance(session, host, season_id=season_id)
    assert before == factor * newyear.coins.host_unsolved
    game_service.refinish(session, game, winner_id=winner)
    assert wallet.balance(session, host, season_id=season_id) == factor * newyear.coins.host_solved
    amounts = dict(
        session.execute(
            select(CurrencyTransfer.reason, CurrencyTransfer.amount).where(
                CurrencyTransfer.to_player_id == winner, CurrencyTransfer.season_id == season_id
            )
        )
        .tuples()
        .all()
    )
    assert amounts == {
        CurrencyReason.SEASON_WIN: factor * newyear.coins.win,
        CurrencyReason.SEASON_OBJECTIVE: 40,
        CurrencyReason.TIER_REWARD: 60,
    }
    xp_by_player = {placed.player_id: placed.xp for placed in xp.standings(session, season_id)}
    assert xp_by_player[host] == newyear.xp.host_solved


def _event_posts(session):
    stmt = (
        select(AnnouncementOutbox)
        .where(AnnouncementOutbox.kind.in_((START, END)))
        .order_by(AnnouncementOutbox.id)
    )
    return list(session.scalars(stmt))


def test_all_nighter_posts_are_localized_and_queued_once(
    session, newyear_season, monkeypatch
) -> None:
    assert lifecycle.next_boundary(session, MIDNIGHT - timedelta(minutes=1)) == MIDNIGHT
    lifecycle.advance(session, MIDNIGHT - timedelta(minutes=1))
    assert _event_posts(session) == []
    lifecycle.advance(session, MIDNIGHT)
    session.commit()
    session.expunge_all()
    lifecycle.advance(session, MIDNIGHT + timedelta(hours=3))
    lifecycle.advance(session, DAY_END)
    start, end = _event_posts(session)
    assert (start.kind, end.kind) == (START, END)
    monkeypatch.setattr("nani_pix_bot.jobs.all_nighter_post.season_background", lambda _id: b"art")
    for lang in ("EN", "RU"):
        greeting = season_posts.RENDERERS[START](session, start, lang)
        goodbye = season_posts.RENDERERS[END](session, end, lang)
        assert greeting is not None
        assert goodbye is not None
        assert "\u00d73" in greeting.text
        assert "Europe/Moscow" in greeting.text
        assert ALL_NIGHTER.names[lang] in greeting.text
        assert ALL_NIGHTER.names[lang] in goodbye.text
        assert greeting.card is not None
        assert greeting.background == b"art"
        assert goodbye.card is None


@pytest.mark.parametrize("cancel", [True, False])
def test_rescheduled_or_cancelled_season_does_not_queue_the_all_nighter(
    session, newyear_season, cancel
) -> None:
    newyear_season.status = SeasonStatus.SCHEDULED
    now = MIDNIGHT - timedelta(days=7)
    if cancel:
        schedule.cancel(session, now)
    else:
        schedule.set_start(session, DAY_END, now)
    lifecycle.advance(session, MIDNIGHT)
    assert not event_day.is_event_day(session, MIDNIGHT)
    assert _event_posts(session) == []
