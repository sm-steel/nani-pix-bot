from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models import ClueAuthorScreenshot, CluePurchase, CurrencyTransfer, Player
from nani_pix_bot.models.enums import (
    ClueKind,
    ClueScreenshotMode,
    EventType,
    GameStatus,
    PixelStage,
    Provider,
)
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.game import Game
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services.clues import author_list, shop, tiles
from nani_pix_bot.services.economy import config, earning
from nani_pix_bot.services.economy.config import EconomyKey
from nani_pix_bot.services.game import guesses
from tests.services.economy.ledger import ledger_balance

STARTER, BUYER = 1, 2
START = 1000
PRICES = config.DEFAULT_AMOUNTS


def _setup(session: Session, *, currency: int = START, **game_fields) -> tuple[Game, Player]:
    buyer = Player(telegram_user_id=BUYER, currency=currency)
    session.add_all([Player(telegram_user_id=STARTER), buyer])
    session.flush()
    fields = {
        "starter_id": STARTER,
        "status": GameStatus.ACTIVE,
        "current_stage": PixelStage.STAGE_1,
        "title_romaji": "Sousou no Frieren",
        "shikimori_id": 52991,
        "clue_metadata": {"year": 2023, "genres": ["Fantasy"], "studio": "Madhouse"},
    }
    fields.update(game_fields)
    game = Game(**fields)
    session.add(game)
    session.flush()
    return game, buyer


def test_offers_list_all_kinds_with_default_prices(session: Session) -> None:
    game, buyer = _setup(session)

    offers = {o.kind: o for o in shop.offers(session, game, buyer, "en")}

    assert 100 <= offers.pop(ClueKind.RANDOM_LETTER).price <= 150
    assert {k: o.price for k, o in offers.items()} == {
        ClueKind.YEAR: 25,
        ClueKind.GENRES: 35,
        ClueKind.STUDIO: 45,
        ClueKind.BLUEPRINT: 70,
        ClueKind.SCREENSHOT: 150,
        ClueKind.TILE: 100,
    }
    assert all(o.affordable for o in offers.values())


def test_offers_hide_text_clues_without_a_title_and_tile_in_hard_mode(session: Session) -> None:
    game, buyer = _setup(
        session,
        title_romaji=None,
        clue_metadata=None,
        hard_mode=True,
        hard_mode_turn=1,
        current_stage=None,
    )

    kinds = {o.kind for o in shop.offers(session, game, buyer, "en")}

    assert kinds == {ClueKind.SCREENSHOT}


def test_offers_hide_screenshot_without_a_screenshot_provider(session: Session) -> None:
    game, buyer = _setup(session, shikimori_id=None)

    assert ClueKind.SCREENSHOT not in {o.kind for o in shop.offers(session, game, buyer, "en")}


def test_offers_mark_unaffordable(session: Session) -> None:
    game, buyer = _setup(session, currency=PRICES[EconomyKey.CLUE_YEAR])

    affordable = {o.kind: o.affordable for o in shop.offers(session, game, buyer, "en")}

    assert affordable[ClueKind.YEAR] is True
    assert affordable[ClueKind.STUDIO] is False


def test_purchase_charges_and_records(session: Session) -> None:
    game, buyer = _setup(session)

    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.STUDIO))

    assert buyer.currency == START - PRICES[EconomyKey.CLUE_STUDIO]
    charge = session.get(CurrencyTransfer, bought.transfer_id)
    assert charge is not None
    assert charge.amount == PRICES[EconomyKey.CLUE_STUDIO]
    assert charge.to_type == "house"
    assert shop.owned_kinds(session, game.id, BUYER) == {ClueKind.STUDIO}


def test_purchase_rejects_already_owned_kind(session: Session) -> None:
    game, buyer = _setup(session)
    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))

    assert refused.value.refusal is shop.Refusal.ALREADY_OWNED
    assert buyer.currency == START - PRICES[EconomyKey.CLUE_YEAR]


def test_purchase_rejects_the_setter(session: Session) -> None:
    game, _ = _setup(session)
    setter = session.get(Player, STARTER)
    assert setter is not None
    setter.currency = 100

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, setter, shop.PurchaseRequest(ClueKind.YEAR))

    assert refused.value.refusal is shop.Refusal.SETTER


def test_purchase_rejects_insufficient_funds_without_charging(session: Session) -> None:
    game, buyer = _setup(session, currency=PRICES[EconomyKey.CLUE_YEAR] - 1)

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))

    assert refused.value.refusal is shop.Refusal.INSUFFICIENT
    assert buyer.currency == PRICES[EconomyKey.CLUE_YEAR] - 1
    assert session.query(CluePurchase).count() == 0


def test_screenshot_price_escalates_and_caps_at_three(session: Session) -> None:
    game, buyer = _setup(session, currency=START)
    prices = []
    for n in range(3):
        prices.append(shop.price(session, game, buyer, ClueKind.SCREENSHOT))
        shop.purchase(
            session,
            game,
            buyer,
            shop.PurchaseRequest(ClueKind.SCREENSHOT, screenshot_url=f"https://x/{n}.jpg"),
        )

    assert prices == [150, 225, 300]
    assert ClueKind.SCREENSHOT not in {o.kind for o in shop.offers(session, game, buyer, "en")}
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(
            session,
            game,
            buyer,
            shop.PurchaseRequest(ClueKind.SCREENSHOT, screenshot_url="https://x/9.jpg"),
        )
    assert refused.value.refusal is shop.Refusal.UNAVAILABLE


def test_round_tile_is_none_until_someone_buys_one(session: Session) -> None:
    game, _ = _setup(session)

    assert tiles.round_tile(session, game.id) is None


def test_first_buyer_picks_the_round_tile_and_a_player_buys_it_once(session: Session) -> None:
    game, buyer = _setup(session)
    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))

    assert tiles.round_tile(session, game.id) == 4
    for index in (4, 5):
        with pytest.raises(shop.ShopRefusedError) as refused:
            shop.purchase(
                session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=index)
            )
        assert refused.value.refusal is shop.Refusal.ALREADY_OWNED
    assert session.query(CluePurchase).count() == 1


def test_later_buyer_gets_the_round_tile_and_a_different_index_is_refused(
    session: Session,
) -> None:
    game, first = _setup(session)
    second = Player(telegram_user_id=3, currency=START)
    session.add(second)
    session.flush()
    shop.purchase(session, game, first, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, second, shop.PurchaseRequest(ClueKind.TILE, tile_index=5))
    assert refused.value.refusal is shop.Refusal.UNAVAILABLE
    assert second.currency == START

    row = shop.purchase(session, game, second, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))
    assert row.tile_index == 4
    assert second.currency == START - shop.price(session, game, second, ClueKind.TILE)


def test_tile_offer_stays_for_others_and_goes_for_the_owner(session: Session) -> None:
    game, buyer = _setup(session)
    other = Player(telegram_user_id=3, currency=START)
    session.add(other)
    session.flush()
    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))

    assert ClueKind.TILE not in {o.kind for o in shop.offers(session, game, buyer, "en")}
    assert ClueKind.TILE in {o.kind for o in shop.offers(session, game, other, "en")}


def test_refunded_only_tile_purchase_unchooses_the_round_tile(session: Session) -> None:
    game, buyer = _setup(session)
    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))
    assert tiles.round_tile(session, game.id) == 4

    shop.refund(session, bought)
    session.flush()

    assert tiles.round_tile(session, game.id) is None
    assert ClueKind.TILE in {o.kind for o in shop.offers(session, game, buyer, "en")}


def test_refunding_the_first_tile_buyer_keeps_the_later_buyers_tile(session: Session) -> None:
    game, first = _setup(session)
    second = Player(telegram_user_id=3, currency=START)
    session.add(second)
    session.flush()
    a_row = shop.purchase(session, game, first, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))
    b_row = shop.purchase(session, game, second, shop.PurchaseRequest(ClueKind.TILE, tile_index=4))

    shop.refund(session, a_row)
    session.flush()

    assert tiles.round_tile(session, game.id) == 4
    assert b_row.tile_index == 4
    assert session.query(CluePurchase).one() is b_row
    assert second.currency == START - shop.price(session, game, second, ClueKind.TILE)


def test_refund_restores_balance_links_the_charge_and_drops_the_purchase(
    session: Session,
) -> None:
    game, buyer = _setup(session)
    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.BLUEPRINT))
    charge_id = bought.transfer_id

    shop.refund(session, bought)
    session.flush()

    assert buyer.currency == START
    refund_row = session.query(CurrencyTransfer).filter_by(reverses_id=charge_id).one()
    assert refund_row.amount == PRICES[EconomyKey.CLUE_BLUEPRINT]
    assert session.query(CluePurchase).count() == 0
    # opening 100 was seeded directly, not via the ledger
    assert buyer.currency == ledger_balance(session, BUYER) + START


def test_active_game_for_rejects_a_different_or_finished_game(session: Session) -> None:
    game, _ = _setup(session)
    assert shop.active_game_for(session, game.id) is game
    assert shop.active_game_for(session, game.id + 1) is None
    game.status = GameStatus.WON
    assert shop.active_game_for(session, game.id) is None


def test_mark_shared_only_once(session: Session) -> None:
    game, buyer = _setup(session)
    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))

    assert shop.mark_shared(session, bought) is True
    assert shop.mark_shared(session, bought) is False


def _historical(session, game, buyer, kind):
    row = CluePurchase(
        game_id=game.id, player_id=buyer.telegram_user_id, kind=kind, token_used=True
    )
    session.add(row)
    session.flush()
    return row


def test_shape_may_be_shared_again_after_a_newer_letter(session: Session) -> None:
    game, buyer = _setup(session)
    shape = _historical(session, game, buyer, ClueKind.TITLE_SHAPE)
    assert shop.mark_shared(session, shape) is True
    assert shop.mark_shared(session, shape) is False

    letter = _historical(session, game, buyer, ClueKind.FIRST_LETTER)
    assert shape.shared_at is not None
    letter.created_at = shape.shared_at + timedelta(seconds=1)

    assert shop.mark_shared(session, shape) is True
    shape.shared_at = letter.created_at + timedelta(seconds=1)  # the re-share's own stamp
    assert shop.mark_shared(session, shape) is False


def test_shape_shared_after_its_letters_is_not_shareable_again(session: Session) -> None:
    game, buyer = _setup(session)
    letter = _historical(session, game, buyer, ClueKind.FIRST_LETTER)
    shape = _historical(session, game, buyer, ClueKind.TITLE_SHAPE)
    assert shop.mark_shared(session, shape) is True
    assert shape.shared_at is not None
    letter.created_at = shape.shared_at - timedelta(seconds=1)

    assert shop.mark_shared(session, shape) is False


def test_a_letter_clue_is_never_shared_twice(session: Session) -> None:
    game, buyer = _setup(session)
    letter = _historical(session, game, buyer, ClueKind.FIRST_LETTER)
    assert shop.mark_shared(session, letter) is True
    other = _historical(session, game, buyer, ClueKind.LAST_LETTER)
    assert letter.shared_at is not None
    other.created_at = letter.shared_at + timedelta(seconds=1)

    assert shop.mark_shared(session, letter) is False


def test_purchase_of_kind(session: Session) -> None:
    game, buyer = _setup(session)
    assert shop.purchase_of_kind(session, game.id, BUYER, ClueKind.BLUEPRINT) is None
    shape = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.BLUEPRINT))

    assert shop.purchase_of_kind(session, game.id, BUYER, ClueKind.BLUEPRINT) is shape
    assert shop.purchase_of_kind(session, game.id, BUYER, ClueKind.STUDIO) is None
    assert shop.purchase_of_kind(session, game.id, BUYER + 1, ClueKind.BLUEPRINT) is None


@pytest.mark.parametrize("index", [None, -1, 6, 64])
def test_purchase_rejects_a_tile_outside_the_grid(session: Session, index) -> None:
    game, buyer = _setup(session, original_image=b"x")

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=index))

    assert refused.value.refusal is shop.Refusal.UNAVAILABLE
    assert buyer.currency == START


@pytest.mark.parametrize("url", [None, ""])
def test_purchase_rejects_a_screenshot_without_a_url(session: Session, url) -> None:
    game, buyer = _setup(session)

    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(
            session, game, buyer, shop.PurchaseRequest(ClueKind.SCREENSHOT, screenshot_url=url)
        )

    assert refused.value.refusal is shop.Refusal.UNAVAILABLE
    assert buyer.currency == START


def test_screenshot_offer_carries_the_owned_count(session: Session) -> None:
    game, buyer = _setup(session)
    shop.purchase(
        session,
        game,
        buyer,
        shop.PurchaseRequest(ClueKind.SCREENSHOT, screenshot_url="https://x/0.jpg"),
    )

    offers = {o.kind: o for o in shop.offers(session, game, buyer, "en")}

    assert offers[ClueKind.SCREENSHOT].owned_screenshots == 1
    assert offers[ClueKind.YEAR].owned_screenshots == 0


def test_refund_game_refunds_every_purchase_of_every_player(session: Session) -> None:
    game, buyer = _setup(session)
    other = Player(telegram_user_id=3, currency=START)
    session.add(other)
    session.flush()
    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.STUDIO))
    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))
    shop.purchase(session, game, other, shop.PurchaseRequest(ClueKind.BLUEPRINT))

    refunded = shop.refund_game(session, game.id)
    session.flush()

    assert refunded == 3
    assert (buyer.currency, other.currency) == (START, START)
    assert session.query(CluePurchase).count() == 0


def test_screenshot_clue_prefers_the_rounds_own_screenshot_source(session: Session) -> None:
    # Identified via Tenrai, but the round's screenshot came from Shikimori.
    game, _ = _setup(
        session, source="tenrai", tenrai_id=1, screenshot_source=Provider.SHIKIMORI, tmdb_id=7
    )

    assert shop.clue_screenshot_providers(game) == [Provider.SHIKIMORI, Provider.TMDB]


def test_screenshot_clue_puts_tmdb_first_when_the_round_used_tmdb(session: Session) -> None:
    game, _ = _setup(session, tmdb_id=7, screenshot_source=Provider.TMDB)

    assert shop.clue_screenshot_providers(game) == [Provider.TMDB, Provider.SHIKIMORI]


def test_screenshot_clue_never_uses_tenrai_pictures(session: Session) -> None:
    # Tenrai's pictures are promotional art (posters) that can show the title.
    game, buyer = _setup(
        session, shikimori_id=None, source="tenrai", tenrai_id=1, screenshot_source=Provider.TENRAI
    )

    assert shop.clue_screenshot_providers(game) == []
    assert ClueKind.SCREENSHOT not in {o.kind for o in shop.offers(session, game, buyer, "en")}


def test_letter_clues_are_not_offered_or_sold_when_no_title_has_a_letter(
    session: Session,
) -> None:
    game, buyer = _setup(session, title_romaji="!!!")

    kinds = {o.kind for o in shop.offers(session, game, buyer, "en")}

    for kind in (ClueKind.BLUEPRINT, ClueKind.RANDOM_LETTER):
        assert kind not in kinds
        with pytest.raises(shop.ShopRefusedError) as refused:
            shop.purchase(session, game, buyer, shop.PurchaseRequest(kind))
        assert refused.value.refusal is shop.Refusal.UNAVAILABLE
    assert buyer.currency == START


def test_ru_clue_titles_drop_english_equal_to_romaji(session: Session) -> None:
    game, _ = _setup(
        session,
        title_russian="Фрирен",
        title_romaji="Sousou no Frieren",
        title_english="SOUSOU NO FRIEREN",
    )

    assert [field.value for field, _ in game_service.clue_titles(game, "RU")] == [
        "russian",
        "romaji",
    ]


def _buy(session: Session, game: Game, buyer: Player, kind: ClueKind) -> CluePurchase:
    return shop.purchase(session, game, buyer, shop.PurchaseRequest(kind))


def test_refundable_purchases_lists_newest_first_with_amounts(session: Session) -> None:
    game, buyer = _setup(session)
    first = _buy(session, game, buyer, ClueKind.YEAR)
    second = _buy(session, game, buyer, ClueKind.STUDIO)

    items = shop.refundable_purchases(session, BUYER)

    assert [i.purchase_id for i in items] == [second.id, first.id]
    assert [i.amount for i in items] == [45, 25]
    assert all(i.game_id == game.id for i in items)


def test_refund_returns_the_amount_and_drops_the_purchase(session: Session) -> None:
    game, buyer = _setup(session)
    bought = _buy(session, game, buyer, ClueKind.YEAR)

    assert shop.refund(session, bought) == 25
    session.flush()

    assert shop.refundable_purchases(session, BUYER) == []
    assert buyer.currency == START
    # opening balance was seeded directly, so the ledger nets to zero
    assert ledger_balance(session, BUYER) == 0


def test_partial_guess_does_not_remove_unrevealed_endpoints(session: Session) -> None:
    game, buyer = _setup(session)
    guesses.log_guess(
        session,
        game,
        guesses.GuessRecord(
            player_id=BUYER, text="x", stage=1, correct=False, partial_reveal="_ _"
        ),
    )
    assert ClueKind.BLUEPRINT in {o.kind for o in shop.offers(session, game, buyer, "en")}


def test_hard_mode_discount_applies_to_prices(session: Session) -> None:
    game, buyer = _setup(
        session, hard_mode=True, hard_mode_turn=1, current_stage=None, hard_mode_clue_discount=40
    )
    assert shop.price(session, game, buyer, ClueKind.SCREENSHOT) == 90  # 150 * 0.6
    assert shop.price(session, game, buyer, ClueKind.YEAR) == 15


def test_discount_never_goes_below_one(session: Session) -> None:
    config.set_amount(session, EconomyKey.CLUE_YEAR, 1)
    game, buyer = _setup(
        session, hard_mode=True, hard_mode_turn=1, current_stage=None, hard_mode_clue_discount=80
    )
    assert shop.price(session, game, buyer, ClueKind.YEAR) == 1


def test_normal_games_ignore_the_column(session: Session) -> None:
    game, buyer = _setup(session, hard_mode_clue_discount=80)
    assert shop.price(session, game, buyer, ClueKind.YEAR) == 25


def _hard_game_with_cashback(
    session: Session, kinds: list[ClueKind], *, percent: int = 50
) -> tuple[Game, Player, list[CluePurchase]]:
    """A HARD MODE game where BUYER bought `kinds`, then the round ended
    unsolved and paid them cashback."""
    game, buyer = _setup(session, hard_mode=True, hard_mode_turn=1, current_stage=None)
    config.set_amount(session, EconomyKey.CLUE_YEAR, 60)
    config.set_amount(session, EconomyKey.CLUE_STUDIO, 100)
    bought = [_buy(session, game, buyer, kind) for kind in kinds]
    config.set_amount(session, EconomyKey.CLUE_CASHBACK_PERCENT, percent)
    earning.award_cashback(session, game)
    session.flush()
    return game, buyer, bought


def test_refund_after_cashback_deducts_the_cashback_already_paid(session: Session) -> None:
    _, buyer, (bought,) = _hard_game_with_cashback(session, [ClueKind.YEAR])  # 60, back 30

    (item,) = shop.refundable_purchases(session, BUYER)
    assert (item.amount, item.cashback_deducted) == (30, 30)
    assert shop.refund(session, bought) == 30
    session.flush()

    assert buyer.currency == START  # cashback + refund == the charge, exactly
    assert ledger_balance(session, BUYER) + START == buyer.currency


def test_refunding_every_purchase_after_cashback_deducts_it_exactly_once(
    session: Session,
) -> None:
    # 60 + 100 spent, 33% back = 52. Pro-rata shares: 52 * 100 // 160 = 32,
    # then the remaining 20 on the last charge.
    _, buyer, (small, big) = _hard_game_with_cashback(
        session, [ClueKind.YEAR, ClueKind.STUDIO], percent=33
    )

    assert shop.refund(session, big) == 68
    session.flush()
    assert shop.refund(session, small) == 40
    session.flush()

    assert buyer.currency == START
    assert ledger_balance(session, BUYER) + START == buyer.currency


def test_refund_after_full_cashback_moves_nothing_but_drops_the_purchase(
    session: Session,
) -> None:
    _, buyer, (bought,) = _hard_game_with_cashback(session, [ClueKind.YEAR], percent=100)

    assert shop.refund(session, bought) == 0
    session.flush()

    assert shop.refundable_purchases(session, BUYER) == []
    assert buyer.currency == START
    assert ledger_balance(session, BUYER) + START == buyer.currency


def test_refund_without_cashback_deducts_nothing(session: Session) -> None:
    game, buyer = _setup(session)
    _buy(session, game, buyer, ClueKind.YEAR)

    (item,) = shop.refundable_purchases(session, BUYER)
    assert (item.amount, item.cashback_deducted) == (25, 0)


def _logged(session: Session, event_type: EventType) -> list[EventLog]:
    stmt = select(EventLog).where(EventLog.event_type == event_type).order_by(EventLog.id)
    return list(session.scalars(stmt))


def test_purchase_logs_a_clue_purchased_event(session: Session) -> None:
    game, buyer = _setup(session)

    shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.BLUEPRINT))

    (row,) = _logged(session, EventType.CLUE_PURCHASED)
    assert (row.actor_id, row.game_id) == (BUYER, game.id)
    assert row.data == {"kind": "blueprint"}


def test_refund_logs_a_clue_refunded_event(session: Session) -> None:
    game, buyer = _setup(session)
    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.BLUEPRINT))

    shop.refund(session, bought)

    (row,) = _logged(session, EventType.CLUE_REFUNDED)
    assert (row.actor_id, row.game_id) == (BUYER, game.id)
    assert row.data == {"kind": "blueprint"}


# --- The author's clue screenshots (issue #450) ---


@pytest.mark.parametrize(
    ("mode", "unsold_author", "has_provider", "expected"),
    [
        (ClueScreenshotMode.RANDOM, 0, False, False),
        (ClueScreenshotMode.RANDOM, 0, True, True),
        (ClueScreenshotMode.RANDOM, 2, False, False),
        (ClueScreenshotMode.RANDOM, 2, True, True),
        (ClueScreenshotMode.AUTHOR, 0, False, False),
        (ClueScreenshotMode.AUTHOR, 0, True, False),
        (ClueScreenshotMode.AUTHOR, 1, False, True),
        (ClueScreenshotMode.AUTHOR, 1, True, True),
        (ClueScreenshotMode.BOTH, 0, False, False),
        (ClueScreenshotMode.BOTH, 0, True, True),
        (ClueScreenshotMode.BOTH, 1, False, True),
        (ClueScreenshotMode.BOTH, 1, True, True),
    ],
)
def test_screenshot_source_open_table(
    mode: ClueScreenshotMode, unsold_author: int, has_provider: bool, expected: bool
) -> None:
    assert (
        shop.screenshot_source_open(mode, unsold_author=unsold_author, has_provider=has_provider)
        is expected
    )


def _author_entry(session: Session, game: Game, url: str | None = None) -> ClueAuthorScreenshot:
    row = ClueAuthorScreenshot(game_id=game.id, url=url, image=b"png", fingerprint=1)
    session.add(row)
    session.flush()
    return row


def _screenshot_offered(session: Session, game: Game, buyer: Player) -> bool:
    return ClueKind.SCREENSHOT in {o.kind for o in shop.offers(session, game, buyer, "en")}


def _buy_entry(session: Session, game: Game, buyer: Player, entry: ClueAuthorScreenshot) -> None:
    request = shop.PurchaseRequest(
        ClueKind.SCREENSHOT,
        screenshot_url=author_list.handout_key(entry),
        screenshot_from_author=True,
    )
    shop.purchase(session, game, buyer, request)


def test_author_mode_offers_without_provider(session: Session) -> None:
    game, buyer = _setup(session, shikimori_id=None, clue_screenshot_mode=ClueScreenshotMode.AUTHOR)
    _author_entry(session, game)

    assert _screenshot_offered(session, game, buyer)


def test_author_mode_used_up_drops_offer(session: Session) -> None:
    game, buyer = _setup(session, clue_screenshot_mode=ClueScreenshotMode.AUTHOR)
    _buy_entry(session, game, buyer, _author_entry(session, game))

    # A provider is on file, but Author's mode never falls back to it.
    assert not _screenshot_offered(session, game, buyer)


def test_both_mode_keeps_offer_from_provider_once_list_used_up(session: Session) -> None:
    game, buyer = _setup(session, clue_screenshot_mode=ClueScreenshotMode.BOTH)
    _buy_entry(session, game, buyer, _author_entry(session, game))

    assert _screenshot_offered(session, game, buyer)


def test_author_entry_shown_as_round_image_is_not_unsold(session: Session) -> None:
    game, buyer = _setup(
        session,
        shikimori_id=None,
        clue_screenshot_mode=ClueScreenshotMode.AUTHOR,
        shown_screenshot_urls=["https://x/main.jpg"],
    )
    _author_entry(session, game, url="https://x/main.jpg")

    assert not _screenshot_offered(session, game, buyer)


def test_author_upload_handout_key_counts_toward_cap(session: Session) -> None:
    game, buyer = _setup(session, clue_screenshot_mode=ClueScreenshotMode.BOTH)
    entry = _author_entry(session, game)

    _buy_entry(session, game, buyer, entry)

    [bought] = session.scalars(select(CluePurchase)).all()
    assert bought.screenshot_url == f"author:{entry.id}"
    assert shop.owned_screenshot_urls(session, game.id, BUYER) == {f"author:{entry.id}"}
    [offer] = [o for o in shop.offers(session, game, buyer, "en") if o.kind is ClueKind.SCREENSHOT]
    assert offer.owned_screenshots == 1


def test_purchase_line_says_where_the_screenshot_came_from(session: Session, log_records) -> None:
    game, buyer = _setup(session, clue_screenshot_mode=ClueScreenshotMode.BOTH)
    _buy_entry(session, game, buyer, _author_entry(session, game))
    shop.purchase(
        session,
        game,
        buyer,
        shop.PurchaseRequest(ClueKind.SCREENSHOT, screenshot_url="https://x/r.jpg"),
    )

    bought = [line for line in log_records if line.message.startswith("bought the screenshot")]
    assert [line.extra["from_author"] for line in bought] == [True, False]
    assert "from the author's list" in bought[0].message
    assert "random pick" in bought[1].message


def test_random_mode_with_a_list_and_no_provider_is_not_offered(session: Session) -> None:
    game, buyer = _setup(session, shikimori_id=None, clue_screenshot_mode=ClueScreenshotMode.RANDOM)
    _author_entry(session, game)

    assert not _screenshot_offered(session, game, buyer)


def test_refundable_player_ids_lists_who_holds_a_purchase_until_it_is_refunded(
    session: Session,
) -> None:
    game, buyer = _setup(session)
    assert shop.refundable_player_ids(session) == []

    bought = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.STUDIO))
    second = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.YEAR))
    assert shop.refundable_player_ids(session) == [BUYER]

    shop.refund(session, bought)
    assert shop.refundable_player_ids(session) == [BUYER]
    shop.refund(session, second)
    assert shop.refundable_player_ids(session) == []


def test_existing_round_preserves_legacy_tile_grid(session):
    game, buyer = _setup(session)
    session.add(Player(telegram_user_id=3))
    session.add(
        CluePurchase(
            game_id=game.id, player_id=3, kind=ClueKind.TILE, tile_index=42, token_used=True
        )
    )
    row = shop.purchase(session, game, buyer, shop.PurchaseRequest(ClueKind.TILE, tile_index=42))
    assert row.tile_index == 42
    assert tiles.round_grid(session, game.id) == (8, 8)
