import pytest
from sqlalchemy.orm import Session

from nani_pix_bot.models import Player
from nani_pix_bot.models.enums import ClueKind, ConsumableKind, GameStatus, PixelStage
from nani_pix_bot.models.game import Game
from nani_pix_bot.services.clues import shop
from nani_pix_bot.services.clues.shop import PurchaseRequest
from nani_pix_bot.services.cosmetics import consumables
from nani_pix_bot.services.economy import earning

TOKEN = ConsumableKind.CLUE_TICKET


@pytest.fixture
def buyer(session: Session) -> Player:
    buyer = Player(telegram_user_id=2, currency=1000)
    session.add_all([Player(telegram_user_id=1), buyer])
    session.flush()
    return buyer


@pytest.fixture
def game(session: Session, buyer: Player) -> Game:
    game = Game(
        starter_id=1,
        status=GameStatus.ACTIVE,
        current_stage=PixelStage.STAGE_1,
        title_romaji="Sousou no Frieren",
        shikimori_id=52991,
    )
    session.add(game)
    session.flush()
    return game


def _give(session: Session, buyer: Player) -> None:
    consumables.add(session, buyer.telegram_user_id, TOKEN, why="test")


def test_a_token_pays_for_the_selected_clue(session, game, buyer) -> None:
    _give(session, buyer)
    before = buyer.currency
    bought = shop.purchase(
        session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT, use_ticket=True)
    )
    assert bought.token_used is True
    assert bought.transfer_id is None
    assert buyer.currency == before
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 0


def test_without_a_token_the_clue_costs_currency_as_before(session, game, buyer) -> None:
    before = buyer.currency
    bought = shop.purchase(session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT))
    assert bought.token_used is False
    assert buyer.currency < before


def test_offers_show_the_token(session, game, buyer) -> None:
    _give(session, buyer)
    assert all(o.token and o.affordable for o in shop.offers(session, game, buyer, "en"))


def test_refunding_a_token_purchase_returns_the_token(session, game, buyer) -> None:
    _give(session, buyer)
    before = buyer.currency
    bought = shop.purchase(
        session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT, use_ticket=True)
    )
    assert shop.refund(session, bought) == 0
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1
    assert buyer.currency == before


def test_a_token_purchase_is_not_refundable_by_an_admin(session, game, buyer) -> None:
    _give(session, buyer)
    shop.purchase(session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT, use_ticket=True))
    assert shop.refundable_purchases(session, buyer.telegram_user_id) == []


def test_a_token_purchase_adds_nothing_to_the_clue_spend(session, game, buyer) -> None:
    _give(session, buyer)
    shop.purchase(session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT, use_ticket=True))
    assert earning.clue_spend(session, game.id) == {}


def test_a_token_purchase_leaves_its_buyer_off_the_refund_list(session, game, buyer) -> None:
    _give(session, buyer)
    shop.purchase(session, game, buyer, PurchaseRequest(ClueKind.BLUEPRINT, use_ticket=True))
    assert shop.refundable_player_ids(session) == []


def test_random_letter_quote_and_purchase_survive_reload(session, game, buyer):
    kind = ClueKind.RANDOM_LETTER
    price = shop.price(session, game, buyer, kind)
    assert 100 <= price <= 150
    _give(session, buyer)
    session.commit()
    session.expire_all()
    offer = next(o for o in shop.offers(session, game, buyer, "en") if o.kind == kind)
    assert offer.price == price
    row = shop.purchase(session, game, buyer, PurchaseRequest(kind, expected_price=price))
    assert buyer.currency == 1000 - price
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1
    assert row.reveal is not None
    letter = row.reveal["romaji"]
    assert letter in game.title_romaji.casefold()
    session.commit()
    session.expire_all()
    assert row.reveal is not None
    assert row.reveal["romaji"] == letter
    assert kind not in {o.kind for o in shop.offers(session, game, buyer, "en")}
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, PurchaseRequest(kind, use_ticket=True))
    assert refused.value.refusal == shop.Refusal.ALREADY_OWNED
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1
    assert shop.refund(session, row) == price
    assert shop.price(session, game, buyer, kind) == price


def test_choice_cannot_switch_payment_on_stale_price_or_empty_inventory(session, game, buyer):
    kind = ClueKind.BLUEPRINT
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, PurchaseRequest(kind, use_ticket=True))
    assert refused.value.refusal == shop.Refusal.NO_TICKET
    _give(session, buyer)
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, PurchaseRequest(kind, expected_price=69))
    assert refused.value.refusal == shop.Refusal.PRICE_CHANGED
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1
    assert buyer.currency == 1000
    assert not shop.owned_kinds(session, game.id, buyer.telegram_user_id)


@pytest.mark.parametrize(
    "kind", [ClueKind.FIRST_LETTER, ClueKind.LAST_LETTER, ClueKind.TITLE_SHAPE]
)
def test_retired_clue_buttons_cannot_spend_a_ticket(session, game, buyer, kind):
    _give(session, buyer)
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, PurchaseRequest(kind, use_ticket=True))
    assert refused.value.refusal == shop.Refusal.UNAVAILABLE
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1


def test_one_ticket_rolls_once_per_title_and_only_charges_once(session, game, buyer):
    game.title_english = "AAAA"
    game.title_romaji = "bbbb"
    game.title_russian = "яяяя"
    _give(session, buyer)
    request = PurchaseRequest(ClueKind.RANDOM_LETTER, use_ticket=True, lang="ru")
    row = shop.purchase(session, game, buyer, request)
    session.commit()
    session.expire_all()
    assert row.reveal == {"lang": "ru", "english": "a", "romaji": "b", "russian": "я"}
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 0
    assert buyer.currency == 1000


@pytest.mark.parametrize("use_ticket", [False, True])
def test_no_random_letter_payment_for_endpoints_alone(session, game, buyer, use_ticket):
    game.title_romaji = "A-B"
    _give(session, buyer)
    kind = ClueKind.RANDOM_LETTER
    assert kind not in {offer.kind for offer in shop.offers(session, game, buyer, "en")}
    with pytest.raises(shop.ShopRefusedError) as refused:
        shop.purchase(session, game, buyer, PurchaseRequest(kind, use_ticket=use_ticket))
    assert refused.value.refusal == shop.Refusal.UNAVAILABLE
    assert buyer.currency == 1000
    assert consumables.count(session, buyer.telegram_user_id, TOKEN) == 1
