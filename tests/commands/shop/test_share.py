from datetime import timedelta
from unittest.mock import AsyncMock

from sqlalchemy import select
from telegram.error import TimedOut

from nani_pix_bot.models import CluePurchase
from nani_pix_bot.models.enums import ClueKind, EventType, GameStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from tests.commands.shop.helpers import (
    make_context,
    make_query,
    purchases,
    seed_game,
    set_currency,
    tap,
)


def _bought(session_factory) -> tuple[int, int]:
    """Seed a historical first-letter purchase."""
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, 0)
    return game_id, _seed_purchase(session_factory, game_id, ClueKind.FIRST_LETTER)


def _seed_purchase(session_factory, game_id: int, kind: ClueKind, **details) -> int:
    with session_factory() as session:
        row = CluePurchase(game_id=game_id, player_id=2, kind=kind, token_used=True, **details)
        session.add(row)
        session.commit()
        return row.id


def _alert(query) -> str:
    assert query.answer.await_args.kwargs["show_alert"] is True
    return query.answer.await_args.args[0]


async def test_sharing_a_text_clue_posts_it_to_the_topic_once(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    context = make_context(session_factory)
    first = make_query(f"shop:share:{purchase_id}")

    await tap(context, first)

    post = context.bot.send_message.await_args
    assert post is not None
    assert post.kwargs["chat_id"] == 555
    assert post.kwargs["message_thread_id"] == 7
    assert post.kwargs["parse_mode"] == "HTML"
    assert "Buyer Name" in post.kwargs["text"]
    assert "First letters of the titles" in post.kwargs["text"]
    assert "• romaji: <b>S</b>" in post.kwargs["text"]
    first.answer.assert_awaited_once_with("Shared with the group.")
    first.edit_message_reply_markup.assert_awaited_once_with(reply_markup=None)
    assert purchases(session_factory)[0].shared_at is not None

    second = make_query(f"shop:share:{purchase_id}")
    await tap(context, second)

    assert "already shared" in _alert(second)
    assert context.bot.send_message.await_count == 1


async def test_sharing_an_image_clue_reuses_the_file_id(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    with session_factory() as session:
        row = session.get(CluePurchase, purchase_id)
        assert row is not None
        row.kind = ClueKind.SCREENSHOT
        row.telegram_file_id = "FILE123"
        session.commit()
    context = make_context(session_factory)
    context.bot.send_photo = AsyncMock()

    await tap(context, make_query(f"shop:share:{purchase_id}"))

    post = context.bot.send_photo.await_args
    assert post is not None
    assert post.kwargs["photo"] == "FILE123"
    assert post.kwargs["chat_id"] == 555
    assert post.kwargs["message_thread_id"] == 7
    assert "Buyer Name" in post.kwargs["caption"]


async def test_image_clue_without_file_id_alerts_failure(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    with session_factory() as session:
        row = session.get(CluePurchase, purchase_id)
        assert row is not None
        row.kind = ClueKind.SCREENSHOT
        session.commit()
    context = make_context(session_factory)
    context.bot.send_photo = AsyncMock()
    query = make_query(f"shop:share:{purchase_id}")

    await tap(context, query)

    assert "try again" in _alert(query)
    context.bot.send_photo.assert_not_awaited()
    assert purchases(session_factory)[0].shared_at is None


async def test_share_after_round_ended_is_refused(session_factory) -> None:
    game_id, purchase_id = _bought(session_factory)
    with session_factory() as session:
        game = session.get(Game, game_id)
        assert game is not None
        game.status = GameStatus.WON
        session.commit()
    context = make_context(session_factory)
    query = make_query(f"shop:share:{purchase_id}")

    await tap(context, query)

    assert "round is over" in _alert(query)
    assert purchases(session_factory)[0].shared_at is None
    assert context.bot.send_message.await_count == 0


async def test_someone_elses_clue_cannot_be_shared(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    context = make_context(session_factory)
    query = make_query(f"shop:share:{purchase_id}", user_id=3)

    await tap(context, query)

    assert "isn't your clue" in _alert(query)
    assert purchases(session_factory)[0].shared_at is None
    assert context.bot.send_message.await_count == 0


async def test_unknown_purchase_is_not_yours(session_factory) -> None:
    context = make_context(session_factory)
    query = make_query("shop:share:9999")

    await tap(context, query)

    assert "isn't your clue" in _alert(query)


async def test_malformed_purchase_id_is_answered_silently(session_factory) -> None:
    context = make_context(session_factory)
    query = make_query("shop:share:abc")

    await tap(context, query)

    query.answer.assert_awaited_once_with()
    assert context.bot.send_message.await_count == 0


async def test_failed_share_post_can_be_retried(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    context = make_context(session_factory)
    context.bot.send_message = AsyncMock(side_effect=TimedOut())
    query = make_query(f"shop:share:{purchase_id}")

    await tap(context, query)

    assert purchases(session_factory)[0].shared_at is None
    assert "try again" in _alert(query)

    retry_context = make_context(session_factory)
    retry = make_query(f"shop:share:{purchase_id}")
    await tap(retry_context, retry)

    retry.answer.assert_awaited_once_with("Shared with the group.")
    assert purchases(session_factory)[0].shared_at is not None


async def test_shared_image_caption_is_sent_as_html(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    with session_factory() as session:
        row = session.get(CluePurchase, purchase_id)
        assert row is not None
        row.kind = ClueKind.SCREENSHOT
        row.telegram_file_id = "FILE123"
        session.commit()
    context = make_context(session_factory)
    context.bot.send_photo = AsyncMock()
    query = make_query(f"shop:share:{purchase_id}")
    query.from_user.full_name = "A&B"

    await tap(context, query)

    post = context.bot.send_photo.await_args
    assert post is not None
    assert post.kwargs["parse_mode"] == "HTML"
    assert "A&amp;B" in post.kwargs["caption"]


def _shared_events(session_factory) -> list[EventLog]:
    with session_factory() as session:
        stmt = select(EventLog).where(EventLog.event_type == EventType.CLUE_SHARED)
        return list(session.scalars(stmt.order_by(EventLog.id)))


async def test_sharing_a_text_clue_records_what_was_shared(session_factory) -> None:
    game_id, purchase_id = _bought(session_factory)
    context = make_context(session_factory)

    await tap(context, make_query(f"shop:share:{purchase_id}"))

    (event,) = _shared_events(session_factory)
    assert (event.actor_id, event.game_id) == (2, game_id)
    assert event.data["purchase_id"] == purchase_id
    assert event.data["kind"] == "first_letter"
    assert "• romaji: <b>S</b>" in event.data["text"]
    assert "Buyer Name" not in event.data["text"]


async def test_a_failed_post_records_no_share_event(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    context = make_context(session_factory)
    context.bot.send_message = AsyncMock(side_effect=TimedOut())

    await tap(context, make_query(f"shop:share:{purchase_id}"))

    assert _shared_events(session_factory) == []


async def test_sharing_an_image_clue_records_file_and_tile(session_factory) -> None:
    _, purchase_id = _bought(session_factory)
    with session_factory() as session:
        row = session.get(CluePurchase, purchase_id)
        assert row is not None
        row.kind = ClueKind.TILE
        row.telegram_file_id = "FILE123"
        row.tile_index = 5
        row.screenshot_url = "https://example.test/shot.png"
        session.commit()
    context = make_context(session_factory)
    context.bot.send_photo = AsyncMock()

    await tap(context, make_query(f"shop:share:{purchase_id}"))

    (event,) = _shared_events(session_factory)
    assert event.data["kind"] == "tile"
    assert event.data["file_id"] == "FILE123"
    assert event.data["tile_index"] == 5
    assert event.data["screenshot_url"] == "https://example.test/shot.png"


async def test_shape_reshare_needs_a_newer_letter_and_records_revealed(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, 0)
    context = make_context(session_factory)
    shape_id = _seed_purchase(session_factory, game_id, ClueKind.TITLE_SHAPE)
    await tap(context, make_query(f"shop:share:{shape_id}"))

    refused = make_query(f"shop:share:{shape_id}")
    await tap(context, refused)
    assert "already shared" in _alert(refused)

    with session_factory() as session:
        shape = session.get(CluePurchase, shape_id)
        assert shape is not None
        assert shape.shared_at is not None
        created_at = shape.shared_at + timedelta(seconds=1)
    _seed_purchase(session_factory, game_id, ClueKind.FIRST_LETTER, created_at=created_at)
    context.bot.send_message.reset_mock()
    again = make_query(f"shop:share:{shape_id}")
    await tap(context, again)

    again.answer.assert_awaited_once_with("Shared with the group.")
    assert context.bot.send_message.await_args.kwargs["chat_id"] == 555
    first, second = _shared_events(session_factory)
    assert first.data["revealed"] == []
    assert second.data["revealed"] == ["first_letter"]


async def test_public_blueprint_does_not_share_the_buyers_random_letter(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, 0)
    random_id = _seed_purchase(
        session_factory, game_id, ClueKind.RANDOM_LETTER, reveal={"letter": "o", "lang": "en"}
    )
    blueprint_id = _seed_purchase(session_factory, game_id, ClueKind.BLUEPRINT)
    context = make_context(session_factory)

    await tap(context, make_query(f"shop:share:{blueprint_id}"))
    await tap(context, make_query(f"shop:share:{random_id}"))

    blueprint, random_letter = _shared_events(session_factory)
    assert "S _ _ _ _ _   _ _   _ _ _ _ _ _ n" in blueprint.data["text"]
    assert blueprint.data["title_positions"] == {"romaji": [0, 16]}
    assert blueprint.data["title_shapes"] == ["romaji"]
    assert "2, 5, 9" in random_letter.data["text"]
    assert "<code>S o _ _ o _   _ o   _ _ _ _ _ _ n</code>" in random_letter.data["text"]
    assert random_letter.data["title_positions"] == {"romaji": [0, 1, 4, 8, 16]}


async def test_combined_share_marks_both_only_after_delivery(session_factory):
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, 0)
    set_currency(session_factory, 3, 500)
    blueprint = _seed_purchase(session_factory, game_id, ClueKind.BLUEPRINT)
    letter = _seed_purchase(
        session_factory, game_id, ClueKind.RANDOM_LETTER, reveal={"lang": "en", "romaji": "o"}
    )
    failed = make_context(session_factory)
    failed.bot.send_message = AsyncMock(side_effect=TimedOut())
    await tap(failed, make_query(f"shop:share:{letter}"))
    assert all(row.shared_at is None for row in purchases(session_factory))
    assert _shared_events(session_factory) == []

    context = make_context(session_factory)
    await tap(context, make_query(f"shop:share:{letter}"))
    (event,) = _shared_events(session_factory)
    assert "🔤 Title Blueprint" in event.data["text"]
    assert "<code>S o _ _ o _   _ o   _ _ _ _ _ _ n</code>" in event.data["text"]
    assert event.data["title_positions"] == {"romaji": [0, 1, 4, 8, 16]}
    assert event.data["title_shapes"] == ["romaji"]
    assert all(row.shared_at is not None for row in purchases(session_factory))
    duplicate = make_query(f"shop:share:{blueprint}")
    await tap(context, duplicate)
    assert "already shared" in _alert(duplicate)
    stale = make_query(f"shop:buy:{game_id}:blueprint:p70", user_id=3)
    await tap(context, stale)
    assert "available" in _alert(stale)
    assert len(purchases(session_factory)) == 2
