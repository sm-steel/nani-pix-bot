from dataclasses import replace

import pytest
from sqlalchemy import select

from nani_pix_bot.models.announcement import AnnouncementOutbox
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import EventType, GameStatus, OutboxKind, SeasonStatus
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.season import SeasonXp
from nani_pix_bot.models.season_progress import SeasonGameCompletion, SeasonGameParticipant
from nani_pix_bot.seasons.content import RunContent
from nani_pix_bot.services import events
from nani_pix_bot.services.achievements import outbox
from nani_pix_bot.services.game import guesses, refinish, state, vote
from nani_pix_bot.services.seasons import dispatch, lifecycle, participation, progress


@pytest.fixture
def handled_events(fake_runs, monkeypatch, freeze_game_clock):
    freeze_game_clock()
    run = fake_runs["demo_1"]
    fake_runs[run.run_id] = replace(run, content=RunContent(()))
    monkeypatch.setattr(dispatch, "_handlers", {})
    seen = []
    dispatch.register(run.run_id, lambda _session, event: seen.append(event))
    return seen


def _guess(session, game, player_id=1):
    return guesses.log_guess(session, game, guesses.GuessRecord(player_id, "guess", 1, False))


def _share(session, game, purchase_id, *, revealed=()):
    return events.emit(
        session,
        EventType.CLUE_SHARED,
        events.Involved(actor_id=1, game_id=game.id),
        purchase_id=purchase_id,
        revealed=revealed,
    )


def test_activation_first_guess_and_published_clue_share(session, tagged_game, handled_events):
    game = tagged_game
    progress.save_progress(session, 1, "equipment", "companion", {"item_id": "first_pet"})
    state.activate_game(session, game)
    progress.save_progress(session, 1, "equipment", "companion", {"item_id": "second_pet"})
    _guess(session, game)
    _guess(session, game)
    _share(session, game, 3)
    _share(session, game, 3)
    _share(session, game, 3, revealed=("first_letter",))
    state.force_unsolved(game, cause="timeout")

    assert [entry.event.event_type for entry in handled_events] == [
        EventType.GAME_ACTIVATED,
        EventType.GUESS,
        EventType.CLUE_SHARED,
        EventType.CLUE_SHARED,
        EventType.GAME_UNSOLVED,
    ]
    assert handled_events[-1].new_participants == (1, 2)
    assert participation.companions_for_game(session, game.season_id, game.id) == {1: "first_pet"}


def test_correction_credits_only_the_new_win(session, tagged_game, handled_events):
    _guess(session, tagged_game)
    state.force_unsolved(tagged_game, cause="timeout")
    refinish(session, tagged_game, winner_id=1)
    receipt = handled_events[-1].event
    assert dispatch.on_event(session, receipt) is dispatch.DispatchResult.DUPLICATE
    events.emit(session, receipt.event_type, events.Involved(1, 2, tagged_game.id), **receipt.data)

    first, correction = handled_events[-2:]
    assert first.first_completion
    assert not first.first_win
    assert correction.first_win
    assert not correction.first_completion
    assert first.completion is correction.completion
    assert first.completion.ordinal == 1
    assert correction.new_participants == ()
    assert len(list(session.scalars(select(SeasonGameParticipant)))) == 2
    assert len([e for e in handled_events if e.first_win]) == 1


def test_bot_vote_counts_one_game_and_omits_bot_host(session, bot_tagged_game, handled_events):
    game = bot_tagged_game
    _guess(session, game)
    game.status = GameStatus.VOTING
    assert vote.close_vote(session, game, forced_winner_id=1) == 1
    assert handled_events[-1].new_participants == (1,)
    assert handled_events[-1].completion.ordinal == 1


def test_stopped_game_never_consumes_an_ordinal(session, tagged_game, handled_events):
    _guess(session, tagged_game)
    season_id, starter_id = tagged_game.season_id, tagged_game.starter_id
    session.delete(tagged_game)
    session.flush()
    following = Game(id=tagged_game.id + 1, starter_id=starter_id, status=GameStatus.SETUP)
    session.add(following)
    state.activate_game(session, following)
    state.force_unsolved(following, cause="timeout")

    assert handled_events[-1].completion.ordinal == 1
    assert handled_events[-1].new_participants == (starter_id,)
    assert following.season_id == season_id


def test_closing_game_failure_rolls_back_completion_payout_and_posts(
    session,
    active_season,
    tagged_game,
    handled_events,
):
    active_season.status = SeasonStatus.CLOSING
    session.commit()
    fail = False

    def milestone(db, event):
        if event.first_completion:
            assert db.get(SeasonGameParticipant, (event.season.id, event.game.id, 2)) is not None
            assert progress.claim(db, event.season.id, "chapter", "first")
            outbox.enqueue_goal(db, OutboxKind.GOAL_MILESTONE, {"game_id": event.game.id})
            if fail:
                raise RuntimeError("milestone unavailable")

    dispatch.register(active_season.run_id, milestone)
    state.force_unsolved(tagged_game, cause="timeout")
    clean = _settlement_trace(session)
    session.rollback()

    fail = True
    with pytest.raises(RuntimeError, match="milestone unavailable"):
        state.force_unsolved(tagged_game, cause="timeout")
    session.rollback()
    assert tagged_game.status is GameStatus.ACTIVE
    assert session.scalar(select(SeasonGameCompletion)) is None
    assert session.scalar(select(AnnouncementOutbox)) is None
    assert session.scalar(select(SeasonXp)) is None

    fail = False
    state.force_unsolved(tagged_game, cause="timeout")
    assert active_season.status is SeasonStatus.ENDED
    assert session.scalar(select(SeasonGameCompletion.ordinal)) == 1
    assert [r.player_id for r in lifecycle.podium(session, active_season.id)] == [2]
    relevant = (
        select(AnnouncementOutbox.kind)
        .where(AnnouncementOutbox.kind.in_((OutboxKind.GOAL_MILESTONE, OutboxKind.SEASON_END)))
        .order_by(AnnouncementOutbox.id)
    )
    assert list(session.scalars(relevant)) == [
        OutboxKind.GOAL_MILESTONE,
        OutboxKind.SEASON_END,
    ]
    assert _settlement_trace(session) == clean


def _settlement_trace(session):
    transfers = select(
        CurrencyTransfer.from_player_id,
        CurrencyTransfer.to_player_id,
        CurrencyTransfer.reason,
        CurrencyTransfer.amount,
    ).order_by(CurrencyTransfer.id)
    xp = select(SeasonXp.player_id, SeasonXp.source, SeasonXp.amount).order_by(SeasonXp.id)
    posts = select(AnnouncementOutbox.kind, AnnouncementOutbox.payload).order_by(
        AnnouncementOutbox.id
    )
    return [session.execute(stmt).all() for stmt in (transfers, xp, posts)]
