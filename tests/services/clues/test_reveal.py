from sqlalchemy.orm import Session

from nani_pix_bot.commands.shop.deliver import paid_text_message
from nani_pix_bot.models import CluePurchase, Game, GameGuess, Player
from nani_pix_bot.models.enums import ClueKind, EventType, GameStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.services.clues import reveal


def _round(session: Session, title: str, **fields) -> tuple[Game, Player]:
    buyer = Player(telegram_user_id=2)
    session.add_all([Player(telegram_user_id=1), buyer])
    game = Game(starter_id=1, title_english=title, status=GameStatus.ACTIVE, **fields)
    session.add(game)
    session.flush()
    return game, buyer


def test_blueprint_remains_sellable_if_a_public_partial_reveal_misses_an_endpoint(
    session: Session,
) -> None:
    game, buyer = _round(session, "AB CD E")
    session.add(
        GameGuess(game_id=game.id, player_id=2, text="AB", stage=1, partial_reveal="AB   _ _   _")
    )
    assert reveal.available(session, game, buyer, ClueKind.BLUEPRINT, "en")

    session.add(
        GameGuess(game_id=game.id, player_id=2, text="E", stage=1, partial_reveal="_ _   _ _   E")
    )
    assert not reveal.available(session, game, buyer, ClueKind.BLUEPRINT, "en")
    assert reveal.roll(session, game, buyer, "en")["english"] in {"c", "d"}


def test_random_letter_after_blueprint_excludes_already_known_letters(session: Session) -> None:
    game, buyer = _round(session, "AbBa")
    blueprint = CluePurchase(game_id=game.id, player_id=2, kind=ClueKind.BLUEPRINT, token_used=True)
    session.add(blueprint)
    saved = reveal.roll(session, game, buyer, "en")
    assert saved == {"english": "b", "lang": "en"}
    random_letter = CluePurchase(
        game_id=game.id, player_id=2, kind=ClueKind.RANDOM_LETTER, token_used=True, reveal=saved
    )
    session.add(random_letter)

    message = paid_text_message(session, game, random_letter, "en")
    assert "2, 3" in message
    assert "<code>A b B a</code>" in message
    assert paid_text_message(session, game, random_letter, "en", shared=True) == message
    assert "<code>A b B a</code>" in paid_text_message(session, game, blueprint, "en")


def test_random_letter_only_reveals_title_shape_after_blueprint(session: Session) -> None:
    game, buyer = _round(session, "AbBa", title_russian="Тест")
    random_letter = CluePurchase(
        game_id=game.id,
        player_id=2,
        kind=ClueKind.RANDOM_LETTER,
        token_used=True,
        reveal={"letter": "т", "lang": "ru"},
    )
    session.add(random_letter)
    assert reveal.available(session, game, buyer, ClueKind.BLUEPRINT, "ru")

    message = paid_text_message(session, game, random_letter, "en", shared=True)
    assert "<code>" not in message
    assert "1, 4" in message


def test_metadata_clues_show_available_values_as_escaped_html(session: Session) -> None:
    game, buyer = _round(session, "AbBa", clue_metadata={"studio": "A&B", "year": 2001})
    assert reveal.available(session, game, buyer, ClueKind.STUDIO, "en")
    assert reveal.available(session, game, buyer, ClueKind.YEAR, "en")
    assert not reveal.available(session, game, buyer, ClueKind.GENRES, "en")
    purchase = CluePurchase(game_id=game.id, player_id=2, kind=ClueKind.STUDIO, token_used=True)
    assert "<b>A&amp;B</b>" in paid_text_message(session, game, purchase, "en")


def test_private_then_shared_blueprint_for_another_buyer(session: Session) -> None:
    game, buyer = _round(session, "AbBca", title_russian="Секрет")
    session.add(Player(telegram_user_id=3))
    session.add(
        CluePurchase(game_id=game.id, player_id=3, kind=ClueKind.BLUEPRINT, token_used=True)
    )
    letter = CluePurchase(
        game_id=game.id,
        player_id=2,
        kind=ClueKind.RANDOM_LETTER,
        token_used=True,
        reveal={"letter": "b", "lang": "ru"},
    )
    session.add(letter)
    assert reveal.available(session, game, buyer, ClueKind.BLUEPRINT, "en")
    assert "<code>" not in paid_text_message(session, game, letter, "ru")
    session.add(
        EventLog(
            event_type=EventType.CLUE_SHARED,
            game_id=game.id,
            actor_id=3,
            data={
                "kind": "blueprint",
                "title_shapes": ["english"],
                "title_positions": {"english": [0, 4]},
            },
        )
    )
    for lang in ("en", "ru"):
        assert not reveal.available(session, game, buyer, ClueKind.BLUEPRINT, lang)
    for shared in (True, False):
        message = paid_text_message(session, game, letter, "ru", shared=shared)
        assert "<code>A b B _ a</code>" in message
        assert message.count("<code>") == 1


def test_independent_letters_across_titles_and_public_shapes(session):
    game, buyer = _round(session, "AbBa", title_romaji="BaAb", title_russian="Щёль")
    session.add(
        EventLog(
            event_type=EventType.CLUE_SHARED,
            game_id=game.id,
            actor_id=1,
            data={
                "kind": "blueprint",
                "title_shapes": ["english", "romaji", "russian"],
                "title_positions": {"english": [0, 3], "romaji": [0, 3], "russian": [0, 2, 3]},
            },
        )
    )
    assert reveal.available(session, game, buyer, ClueKind.RANDOM_LETTER, "ru")
    saved = reveal.roll(session, game, buyer, "ru")
    assert saved == {"lang": "ru", "english": "b", "romaji": "a", "russian": "ё"}
    row = CluePurchase(
        game_id=game.id, player_id=2, kind=ClueKind.RANDOM_LETTER, token_used=True, reveal=saved
    )
    session.add(row)
    session.commit()
    session.expire_all()
    for shared in (False, True):
        message = paid_text_message(session, game, row, "en", shared=shared)
        for title in ("A b B a", "B a A b", "Щ ё л ь"):
            assert f"<code>{title}</code>" in message
    positions, _ = reveal.shared_title_details(game, row, set(), "en")
    assert positions == {"english": [1, 2], "romaji": [1, 2], "russian": [1]}
    assert not reveal.available(session, game, buyer, ClueKind.RANDOM_LETTER, "ru")


def test_letter_skips_complete_and_duplicate_titles(session):
    game, buyer = _round(session, "aba", title_romaji="ABA", title_russian="Я")
    session.add(
        CluePurchase(game_id=game.id, player_id=2, kind=ClueKind.BLUEPRINT, token_used=True)
    )
    assert reveal.roll(session, game, buyer, "ru") == {"lang": "ru", "romaji": "b"}


def test_private_blueprint_uses_only_the_letter_rolled_for_each_title(session):
    game, _ = _round(session, "Abca", title_romaji="Adca")
    shape = CluePurchase(game_id=game.id, player_id=2, kind=ClueKind.BLUEPRINT, token_used=True)
    letter = CluePurchase(
        game_id=game.id,
        player_id=2,
        kind=ClueKind.RANDOM_LETTER,
        token_used=True,
        reveal={"lang": "en", "english": "b", "romaji": "c"},
    )
    session.add_all([letter, shape])
    for row in (shape, letter):
        dm = paid_text_message(session, game, row, "en")
        assert "A b _ a" in dm
        assert "A _ c a" in dm
    assert paid_text_message(session, game, letter, "en", shared=True) == paid_text_message(
        session, game, letter, "en"
    )


def test_random_letter_requires_an_interior_occurrence_before_blueprint(session: Session) -> None:
    game, buyer = _round(session, "!AbC!", title_romaji="Aaq", title_russian="Я")
    assert reveal.roll(session, game, buyer, "ru") == {"lang": "ru", "english": "b", "romaji": "a"}
