from nani_pix_bot.commands.shop.keyboards import shop_keyboard
from nani_pix_bot.models.enums import ClueKind
from nani_pix_bot.services.clues.shop import Offer


def _labels(offer: Offer, lang: str) -> list[str]:
    return [b.text for row in shop_keyboard([offer], 1, lang).inline_keyboard for b in row]


def test_a_ticket_eligible_offer_shows_its_pixel_price() -> None:
    offer = Offer(ClueKind.BLUEPRINT, 100, True, token=True)

    label = _labels(offer, "en")[0]

    assert "100 💠" in label


def test_a_ticket_eligible_offer_is_translated() -> None:
    offer = Offer(ClueKind.BLUEPRINT, 100, True, token=True)

    assert "Форма названия и крайние буквы" in _labels(offer, "ru")[0]
