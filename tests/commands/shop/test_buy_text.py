from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from telegram.error import TimedOut

from nani_pix_bot.commands.shop import callbacks
from nani_pix_bot.models.currency_transfer import CurrencyTransfer
from nani_pix_bot.models.enums import ConsumableKind, GameStatus
from nani_pix_bot.services import i18n
from nani_pix_bot.services.cosmetics import consumables
from nani_pix_bot.services.economy.config import EconomyKey
from tests.commands.shop.helpers import (
    PRICES,
    RICH,
    balance,
    give_tickets,
    make_context,
    make_query,
    purchases,
    seed_game,
    set_currency,
    tap,
    tickets,
)


async def test_buying_blueprint_dms_the_shape_and_charges(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)

    await tap(context, make_query(f"shop:buy:{game_id}:blueprint:p70"))

    dm = context.bot.send_message.await_args_list[0]
    assert dm.kwargs["chat_id"] == 2
    assert dm.kwargs["parse_mode"] == "HTML"
    assert "<code>" in dm.kwargs["text"]
    assert dm.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.startswith("shop:share:")
    assert balance(session_factory) == RICH - PRICES[EconomyKey.CLUE_BLUEPRINT]
    notice = context.bot.send_message.await_args_list[1]
    assert notice.kwargs["chat_id"] == 555
    assert notice.kwargs["message_thread_id"] == 7
    assert "Buyer Name" in notice.kwargs["text"]
    assert "Title Blueprint" in notice.kwargs["text"]


@pytest.mark.parametrize("use_ticket", [True, False])
async def test_payment_selection_spends_only_the_chosen_method(
    session_factory, use_ticket, monkeypatch
) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    give_tickets(session_factory, 2)
    context = make_context(session_factory)
    monkeypatch.setattr(callbacks, "post_bought_notice", AsyncMock())
    query = make_query(f"shop:buy:{game_id}:blueprint:q70")

    await tap(context, query)

    pixels, ticket, _ = [
        row[0] for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    ]
    assert pixels.text == i18n.t("shop.pay_pixels", "en", price=70)
    assert ticket.text == i18n.t("shop.pay_ticket", "en", count=2)
    assert purchases(session_factory) == []
    assert balance(session_factory) == RICH
    assert tickets(session_factory) == 2
    payment = ticket if use_ticket else pixels
    await tap(context, make_query(payment.callback_data))
    await tap(context, make_query(payment.callback_data))

    [purchase] = purchases(session_factory)
    assert purchase.token_used is use_ticket
    assert tickets(session_factory) == (1 if use_ticket else 2)
    assert balance(session_factory) == (RICH if use_ticket else RICH - 70)


async def test_back_restores_menu_without_spending(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    give_tickets(session_factory)
    context = make_context(session_factory)
    query = make_query(f"shop:buy:{game_id}:blueprint:q70")
    await tap(context, query)
    back = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[-1][0]
    restored = make_query(back.callback_data)

    await tap(context, restored)

    assert "Tickets available: 1" in restored.edit_message_text.await_args.args[0]
    assert tickets(session_factory) == 1
    assert balance(session_factory) == RICH
    assert purchases(session_factory) == []


async def test_missing_ticket_does_not_fall_back_to_pixels(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    give_tickets(session_factory)
    context = make_context(session_factory)
    query = make_query(f"shop:buy:{game_id}:blueprint:q70")
    await tap(context, query)
    ticket = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[1][0]
    with session_factory() as session:
        assert consumables.take(session, 2, ConsumableKind.CLUE_TICKET)
        session.commit()

    payment = make_query(ticket.callback_data)
    await tap(context, payment)

    assert payment.answer.await_args.args[0] == i18n.t("shop.refusal.no_ticket", "en")
    assert balance(session_factory) == RICH
    assert purchases(session_factory) == []


@pytest.mark.parametrize("callback", ["buy:{game_id}:blueprint:p69", "pay:{game_id}:blueprint:p69"])
async def test_a_stale_price_is_refused(session_factory, callback) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    query = make_query("shop:" + callback.format(game_id=game_id))

    await tap(context, query)

    assert query.answer.await_args.args[0] == i18n.t("shop.refusal.price_changed", "en")
    assert balance(session_factory) == RICH
    assert purchases(session_factory) == []


@pytest.mark.parametrize("kind", ["first_letter", "last_letter", "title_shape"])
async def test_legacy_clue_purchases_are_refused(session_factory, kind) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    query = make_query(f"shop:buy:{game_id}:{kind}:p100")

    await tap(context, query)

    assert query.answer.await_args.kwargs["show_alert"] is True
    assert balance(session_factory) == RICH
    assert purchases(session_factory) == []


async def test_second_tap_on_same_item_is_not_charged(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    data = f"shop:buy:{game_id}:blueprint:p70"

    await tap(context, make_query(data))
    second = make_query(data)
    await tap(context, second)

    second.answer.assert_awaited_once()
    assert second.answer.await_args.kwargs["show_alert"] is True
    assert "already have" in second.answer.await_args.args[0]
    assert balance(session_factory) == RICH - PRICES[EconomyKey.CLUE_BLUEPRINT]
    assert len(purchases(session_factory)) == 1


async def test_buy_for_finished_game_is_refused_without_charge(session_factory) -> None:
    game_id = seed_game(session_factory, status=GameStatus.WON)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    query = make_query(f"shop:buy:{game_id}:blueprint:p70")

    await tap(context, query)

    assert "That round is over" in query.answer.await_args.args[0]
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert purchases(session_factory) == []
    assert balance(session_factory) == RICH
    context.bot.send_message.assert_not_awaited()


async def test_failed_delivery_refunds_the_purchase(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    context.bot.send_message = AsyncMock(side_effect=TimedOut())
    query = make_query(f"shop:buy:{game_id}:blueprint:p70")

    await tap(context, query)

    assert balance(session_factory) == RICH
    assert purchases(session_factory) == []
    with session_factory() as session:
        transfers = list(session.scalars(select(CurrencyTransfer)))
    assert any(t.reverses_id is not None for t in transfers)
    assert "refunded" in query.answer.await_args.args[0]
    assert query.answer.await_args.kwargs["show_alert"] is True
    # only the failed DM was attempted; no topic notice for a refunded buy
    assert context.bot.send_message.await_count == 1


async def test_unaffordable_is_refused_with_balance(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, 5)
    context = make_context(session_factory)
    query = make_query(f"shop:buy:{game_id}:blueprint:p70")

    await tap(context, query)

    assert "you have 5" in query.answer.await_args.args[0]
    assert balance(session_factory) == 5
    assert purchases(session_factory) == []


async def test_non_member_is_refused(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory, member=False)
    query = make_query(f"shop:buy:{game_id}:blueprint:p70")

    await tap(context, query)

    assert "member of the group" in query.answer.await_args.args[0]
    assert balance(session_factory) == RICH


async def test_malformed_data_is_answered_silently_without_charge(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    for data in (
        "shop:buy:abc:blueprint:p70",
        f"shop:buy:{game_id}:bogus",
        f"shop:buy:{game_id}:blueprint:extra",
        "shop:buy:1",
    ):
        context = make_context(session_factory)
        query = make_query(data)
        await tap(context, query)
        query.answer.assert_awaited_once_with()
        context.bot.send_message.assert_not_awaited()
    assert balance(session_factory) == RICH


async def test_malformed_callback_answers_silently(session_factory) -> None:
    query = make_query("shop:nonsense:1")
    await tap(make_context(session_factory), query)
    query.answer.assert_awaited_once_with()


async def test_notice_failure_does_not_break_the_purchase(session_factory) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    context.bot.send_message = AsyncMock(side_effect=[MagicMock(), TimedOut()])
    query = make_query(f"shop:buy:{game_id}:blueprint:p70")

    await tap(context, query)

    assert balance(session_factory) == RICH - PRICES[EconomyKey.CLUE_BLUEPRINT]
    assert len(purchases(session_factory)) == 1
    query.answer.assert_awaited_once_with()


async def test_successful_purchase_logs_delivery_and_notice_at_info(
    session_factory, log_records
) -> None:
    """Issue #228: the purchase line is logged when the 💠 is charged; the
    DM and the topic notice that follow need their own trace."""
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)

    await tap(context, make_query(f"shop:buy:{game_id}:blueprint:p70"))

    info = [r for r in log_records if r.level == "INFO"]
    (dm,) = [r for r in info if r.message.startswith("DM'd the blueprint clue (purchase ")]
    assert (dm.extra["game_id"], dm.extra["kind"]) == (game_id, "blueprint")
    assert isinstance(dm.extra["purchase_id"], int)
    (notice,) = [
        r for r in info if r.message == "posted the blueprint clue-bought notice to the group"
    ]
    assert (notice.extra["game_id"], notice.extra["kind"]) == (game_id, "blueprint")


async def test_notice_failure_is_logged_with_its_game(session_factory, log_records) -> None:
    game_id = seed_game(session_factory)
    set_currency(session_factory, 2, RICH)
    context = make_context(session_factory)
    context.bot.send_message = AsyncMock(side_effect=[MagicMock(), TimedOut()])

    await tap(context, make_query(f"shop:buy:{game_id}:blueprint:p70"))

    message = "could not post the blueprint clue-bought notice"
    (line,) = [r for r in log_records if r.message == message]
    assert (line.level, line.extra["game_id"]) == ("WARNING", game_id)


async def test_another_players_public_blueprint_invalidates_old_payment(session_factory):
    game_id = seed_game(session_factory)
    for player in (2, 3):
        set_currency(session_factory, player, RICH)
    give_tickets(session_factory)
    context = make_context(session_factory)
    await tap(context, make_query(f"shop:buy:{game_id}:blueprint:p70", user_id=3))
    (private,) = purchases(session_factory)
    query = make_query(f"shop:buy:{game_id}:blueprint:q70")
    await tap(context, query)
    buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    await tap(context, make_query(f"shop:share:{private.id}", user_id=3))
    for row in buttons[:2]:
        payment = make_query(row[0].callback_data)
        await tap(context, payment)
        assert payment.answer.await_args.args[0] == i18n.t("shop.refusal.unavailable", "en")
    assert balance(session_factory) == RICH
    assert tickets(session_factory) == 1
    assert len(purchases(session_factory)) == 1
