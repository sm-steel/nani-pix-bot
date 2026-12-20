from io import BytesIO

import pytest
from PIL import Image

from nani_pix_bot.services.cards.finale_postcard import (
    ClubFriend,
    PostcardArt,
    PostcardSnapshot,
    compose_postcard,
    friendship_leader,
)
from nani_pix_bot.services.cards.render import CARD_SIZE


def _asset(color, size=(72, 72)):
    buffer = BytesIO()
    Image.new("RGBA", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def test_friendship_ties_follow_club_order_and_empty_history_has_no_leader():
    assert friendship_leader({ClubFriend.REI: 9, ClubFriend.HINA: 9, ClubFriend.NANI: 8}) is (
        ClubFriend.HINA
    )
    assert friendship_leader({ClubFriend.SOUTA: 9, ClubFriend.NANI: 9}) is ClubFriend.NANI
    assert friendship_leader({ClubFriend.HINA: 0}) is None


@pytest.mark.parametrize(
    ("lang", "greeting", "highlights"),
    [
        ("en", "I saved you a seat", "12 played · 4 hosted · 3 won"),
        ("ru", "Увидимся на следующем показе", "Игр: 12 · \u0412 роли ведущего: 4 · Побед: 3"),
    ],
)
def test_postcard_is_localized_and_repeatable_without_a_pet(lang, greeting, highlights):
    snapshot = PostcardSnapshot("Я" * 300, ClubFriend.REI, played=12, hosted=4, won=3)
    original = compose_postcard(snapshot, PostcardArt(), lang)
    assert original == compose_postcard(snapshot, PostcardArt(), lang)
    png, caption = original
    assert Image.open(BytesIO(png)).size == CARD_SIZE
    assert greeting in caption
    assert highlights in caption
    assert len(caption) < 280


def test_card_composites_frozen_art_and_handles_missing_or_broken_layers():
    snapshot = PostcardSnapshot("Player", None, played=1, hosted=0, won=0)
    starter, generic = compose_postcard(snapshot, PostcardArt(), "en")
    broken, _ = compose_postcard(
        snapshot, PostcardArt(companion=b"missing", costume=b"missing"), "en"
    )
    assert broken == starter
    assert "Thanks for spending the marathon with us" in generic

    art = PostcardArt(
        banner=_asset("navy"),
        costume=_asset("yellow"),
        companion=_asset("cyan"),
        keepsake=_asset("lime"),
        seal=_asset("orange"),
        frame=_asset((64, 0, 0, 80)),
    )
    personalized, caption = compose_postcard(snapshot, art, "en")
    assert caption == generic
    assert personalized != starter
    colors = Image.open(BytesIO(personalized)).getcolors(maxcolors=1_000_000)
    assert colors is not None
    assert {(255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 165, 0)} <= {
        color for _, color in colors
    }
