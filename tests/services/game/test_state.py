from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import ConsumableKind, GameStatus, PixelStage, Provider
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.game_guess import GameGuess
from nani_pix_bot.models.halloween import ArmedOfuda
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.stage_config import StageConfig
from nani_pix_bot.models.turn_state import TurnState
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services import quiet_hours, settings
from nani_pix_bot.services.cosmetics import consumables
from nani_pix_bot.services.game import guesses, state, turns
from nani_pix_bot.services.quiet_hours import QuietHours
from nani_pix_bot.services.search.anilist import AniListResult
from nani_pix_bot.services.search.shikimori import ShikimoriResult
from nani_pix_bot.services.search.tenrai import TenraiResult
from nani_pix_bot.services.search.tmdb import TMDBResult

_FRIEREN = AniListResult(
    anilist_id=99,
    title_romaji="Sousou no Frieren",
    title_english="Frieren: Beyond Journey's End",
    title_native="葬送のフリーレン",
    synonyms=["Frieren"],
    year=2023,
    clue_metadata={"year": 2023, "genres": ["Adventure"], "studio": "Madhouse"},
)

_FRIEREN_SHIKIMORI = ShikimoriResult(
    shikimori_id=52991,
    title_romaji="Sousou no Frieren",
    title_english="Frieren: Beyond Journey's End",
    title_russian="Провожающая в последний путь Фрирен",
    synonyms=["Frieren at the Funeral"],
    clue_metadata={"year": 2023, "genres": ["Adventure"]},
)

_FRIEREN_TENRAI = TenraiResult(
    tenrai_id=52991,
    title_romaji="Sousou no Frieren",
    title_english="Frieren: Beyond Journey's End",
    title_native="葬送のフリーレン",
    synonyms=["Frieren at the Funeral"],
)

_FRIEREN_TMDB = TMDBResult(
    tmdb_id=209867,
    title_romaji=None,
    title_english="Frieren: Beyond Journey's End",
    title_native="葬送のフリーレン",
    synonyms=[],
)


def test_prioritized_title_prefers_english_for_a_non_ru_lang() -> None:
    variants = game_service.TitleVariants(
        english="Frieren: Beyond Journey's End",
        romaji="Sousou no Frieren",
        native="葬送のフリーレン",
        russian="Провожающая в последний путь Фрирен",
    )

    assert game_service.prioritized_title(variants, lang="EN") == "Frieren: Beyond Journey's End"


def test_prioritized_title_prefers_russian_for_ru_lang() -> None:
    # This is the exact rule commands/dm_start/keyboards.py's result-
    # picker button labels must also use — the same function backs
    # both, so they can't drift apart (see issue #50's follow-up).
    variants = game_service.TitleVariants(
        english="Frieren: Beyond Journey's End",
        romaji="Sousou no Frieren",
        native="葬送のフリーレン",
        russian="Провожающая в последний путь Фрирен",
    )

    assert (
        game_service.prioritized_title(variants, lang="RU") == "Провожающая в последний путь Фрирен"
    )


def test_prioritized_title_falls_back_when_russian_is_unset_for_ru_lang() -> None:
    variants = game_service.TitleVariants(english="Frieren: Beyond Journey's End")

    assert game_service.prioritized_title(variants, lang="RU") == "Frieren: Beyond Journey's End"


def test_prioritized_title_falls_back_to_a_literal_question_mark() -> None:
    assert game_service.prioritized_title(game_service.TitleVariants(), lang="EN") == "?"


def test_display_title_prefers_english_for_a_non_ru_bot() -> None:
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_english="Frieren: Beyond Journey's End",
        title_romaji="Sousou no Frieren",
        title_native="葬送のフリーレン",
        title_russian="Провожающая в последний путь Фрирен",
    )

    assert game_service.display_title(game, "EN") == "Frieren: Beyond Journey's End"


def test_display_title_prefers_russian_for_a_ru_bot() -> None:
    # A RU-language bot's AniList/Shikimori result-picker buttons already
    # prefer the Russian title first (see commands/dm_start/keyboards.py's
    # _shikimori_label) — display_title() must agree, or the confirmation
    # preview shows a different title than the button the starter tapped
    # (see issue #50's follow-up: a mismatched "Grand Blue"/"Grand Blue
    # Dreaming" case surfaced exactly this).
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_english="Frieren: Beyond Journey's End",
        title_romaji="Sousou no Frieren",
        title_native="葬送のフリーレン",
        title_russian="Провожающая в последний путь Фрирен",
    )

    assert game_service.display_title(game, "RU") == "Провожающая в последний путь Фрирен"


def test_display_title_falls_back_to_english_for_a_ru_bot_with_no_russian_title() -> None:
    # An AniList-sourced game never has title_russian set at all — a
    # RU-language bot must still fall back through the rest of the chain
    # rather than landing on "?".
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_english="Frieren: Beyond Journey's End",
        title_romaji="Sousou no Frieren",
    )

    assert game_service.display_title(game, "RU") == "Frieren: Beyond Journey's End"


def test_display_title_falls_back_to_russian_when_only_that_is_set() -> None:
    # A Shikimori-only result has no English/romaji/native title — before
    # consolidating this fallback chain, three of its four copies
    # (commands/guess.py, correct.py, stop.py) skipped straight to "?"
    # here instead of using the Russian title.
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_russian="Провожающая в последний путь Фрирен",
    )

    assert game_service.display_title(game, "EN") == "Провожающая в последний путь Фрирен"


def test_display_title_falls_back_to_a_literal_question_mark() -> None:
    game = Game(starter_id=1, original_image=b"f")

    assert game_service.display_title(game, "EN") == "?"


@pytest.mark.parametrize(
    ("variants", "lang", "expected"),
    [
        (
            game_service.TitleVariants(russian="Фрирен", english="E", romaji="R", native="N"),
            "RU",
            (game_service.TitleField.RUSSIAN, "Фрирен"),
        ),
        (
            game_service.TitleVariants(english="E", romaji="R", native="N"),
            "RU",
            (game_service.TitleField.ENGLISH, "E"),
        ),
        (
            game_service.TitleVariants(romaji="R", native="N"),
            "RU",
            (game_service.TitleField.ROMAJI, "R"),
        ),
        (
            game_service.TitleVariants(native="N"),
            "RU",
            (game_service.TitleField.NATIVE, "N"),
        ),
        (
            game_service.TitleVariants(english="E", russian="Фрирен"),
            "EN",
            (game_service.TitleField.ENGLISH, "E"),
        ),
        (
            game_service.TitleVariants(romaji="R", russian="Фрирен"),
            "EN",
            (game_service.TitleField.ROMAJI, "R"),
        ),
        (
            game_service.TitleVariants(native="N", russian="Фрирен"),
            "EN",
            (game_service.TitleField.NATIVE, "N"),
        ),
        (
            game_service.TitleVariants(russian="Фрирен"),
            "EN",
            (game_service.TitleField.RUSSIAN, "Фрирен"),
        ),
    ],
)
def test_prioritized_title_field_follows_the_fallback_chain(variants, lang, expected) -> None:
    assert game_service.prioritized_title_field(variants, lang=lang) == expected


def test_prioritized_title_field_is_none_without_any_title() -> None:
    assert game_service.prioritized_title_field(game_service.TitleVariants(), lang="EN") is None


def test_prioritized_title_keeps_its_question_mark_fallback() -> None:
    assert game_service.prioritized_title(game_service.TitleVariants(), lang="EN") == "?"


def test_display_title_field_reads_the_game() -> None:
    game = Game(title_english=None, title_romaji="Sousou no Frieren", title_russian=None)
    assert game_service.display_title_field(game, "RU") == (
        game_service.TitleField.ROMAJI,
        "Sousou no Frieren",
    )


def _titles_game(**fields: str | None) -> Game:
    return Game(**fields)


def test_clue_titles_lists_group_language_then_romaji_then_english_for_ru() -> None:
    game = _titles_game(
        title_russian="Фрирен", title_romaji="Sousou no Frieren", title_english="Frieren"
    )
    fields = [field for field, _ in game_service.clue_titles(game, "RU")]
    assert fields == [
        game_service.TitleField.RUSSIAN,
        game_service.TitleField.ROMAJI,
        game_service.TitleField.ENGLISH,
    ]


def test_clue_titles_for_en_leaves_out_russian() -> None:
    game = _titles_game(
        title_russian="Фрирен", title_romaji="Sousou no Frieren", title_english="Frieren"
    )
    fields = [field for field, _ in game_service.clue_titles(game, "EN")]
    assert fields == [game_service.TitleField.ENGLISH, game_service.TitleField.ROMAJI]


def test_clue_titles_with_only_romaji() -> None:
    game = _titles_game(title_romaji="Sousou no Frieren")
    assert game_service.clue_titles(game, "EN") == [
        (game_service.TitleField.ROMAJI, "Sousou no Frieren")
    ]


def test_clue_titles_lists_identical_text_once_ignoring_case() -> None:
    game = _titles_game(title_romaji="Naruto", title_english=" naruto ")
    assert game_service.clue_titles(game, "RU") == [(game_service.TitleField.ENGLISH, " naruto ")]


def test_clue_titles_with_only_native_uses_it_as_the_default() -> None:
    game = _titles_game(title_native="葬送のフリーレン")
    assert game_service.clue_titles(game, "EN") == [
        (game_service.TitleField.NATIVE, "葬送のフリーレン")
    ]


def test_clue_titles_native_is_not_added_beside_other_titles() -> None:
    game = _titles_game(title_native="葬送のフリーレン", title_english="Frieren")
    fields = [field for field, _ in game_service.clue_titles(game, "EN")]
    assert fields == [game_service.TitleField.ENGLISH]


def test_clue_titles_is_empty_without_any_title() -> None:
    assert game_service.clue_titles(_titles_game(), "EN") == []


def test_match_candidates_includes_every_title_variant_and_synonym() -> None:
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_romaji="Sousou no Frieren",
        title_english="Frieren: Beyond Journey's End",
        title_native="葬送のフリーレン",
        title_russian="Провожающая в последний путь Фрирен",
        synonyms=["Frieren", "Frieren at the Funeral"],
    )

    assert game_service.match_candidates(game) == [
        "Sousou no Frieren",
        "Frieren: Beyond Journey's End",
        "葬送のフリーレン",
        "Провожающая в последний путь Фрирен",
        "Frieren",
        "Frieren at the Funeral",
    ]


def test_match_candidates_omits_unset_fields() -> None:
    # A Shikimori-only result never has title_native set — this is the
    # "Grand Blue" scenario: title_romaji is the only variant besides
    # title_english, and it must still show up.
    game = Game(
        starter_id=1,
        original_image=b"f",
        title_romaji="Grand Blue",
        title_english="Grand Blue Dreaming",
        title_russian="Необъятный океан",
    )

    assert game_service.match_candidates(game) == [
        "Grand Blue",
        "Grand Blue Dreaming",
        "Необъятный океан",
    ]


def test_match_candidates_omits_none_synonyms_list() -> None:
    game = Game(starter_id=1, original_image=b"f", title_english="Some Anime")

    assert game_service.match_candidates(game) == ["Some Anime"]


def test_can_start_is_true_with_no_game_and_no_turn_state(session: Session) -> None:
    assert game_service.can_start(session, user_id=1) is True


def test_can_start_is_false_when_a_game_is_active(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    session.add(Game(starter_id=1, original_image=b"f", status=GameStatus.ACTIVE))
    session.commit()

    assert game_service.can_start(session, user_id=2) is False


def test_can_start_is_false_when_turn_designated_to_someone_else(session: Session) -> None:
    session.add_all([Player(telegram_user_id=1), Player(telegram_user_id=2)])
    session.add(TurnState(id=1, next_starter_id=2))
    session.commit()

    assert game_service.can_start(session, user_id=1) is False


def test_can_start_is_true_for_the_designated_starter(session: Session) -> None:
    session.add(Player(telegram_user_id=2))
    session.add(TurnState(id=1, next_starter_id=2))
    session.commit()

    assert game_service.can_start(session, user_id=2) is True


def test_create_setup_game_persists_a_setup_row(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()

    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.original_image == b"file123"
    assert fetched.starter_id == 1


def test_create_setup_game_allows_no_image_yet(session: Session) -> None:
    # The screenshot-less /newgame entry point creates the row before any
    # image exists — it's filled in once a screenshot is picked, later.
    session.add(Player(telegram_user_id=1))
    session.commit()

    game = game_service.create_setup_game(session, starter_id=1)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.original_image is None


def test_create_setup_game_sets_a_one_hour_setup_deadline(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    before = datetime.now(UTC).replace(tzinfo=None)

    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    assert game.setup_deadline is not None
    delta_seconds = (game.setup_deadline - before).total_seconds()
    assert delta_seconds == pytest.approx(game_service.SETUP_ABANDON_DELAY.total_seconds(), abs=5)


def test_stage_result_assigns_anilist_fields_without_changing_status(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.anilist_id == 99
    assert fetched.title_romaji == "Sousou no Frieren"
    assert fetched.synonyms == ["Frieren"]
    assert fetched.source == "anilist"
    assert fetched.title_russian is None
    assert fetched.clue_metadata == _FRIEREN.clue_metadata


def test_stage_result_assigns_shikimori_fields_including_russian_title(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN_SHIKIMORI, source=Provider.SHIKIMORI)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.anilist_id is None
    assert fetched.shikimori_id == 52991
    assert fetched.title_romaji == "Sousou no Frieren"
    assert fetched.title_russian == "Провожающая в последний путь Фрирен"
    assert fetched.synonyms == ["Frieren at the Funeral"]
    assert fetched.source == "shikimori"


def test_stage_result_assigns_tenrai_fields_including_native_title(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN_TENRAI, source=Provider.TENRAI)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.anilist_id is None
    assert fetched.tenrai_id == 52991
    assert fetched.title_romaji == "Sousou no Frieren"
    assert fetched.title_native == "葬送のフリーレン"
    assert fetched.synonyms == ["Frieren at the Funeral"]
    assert fetched.source == "tenrai"


def test_stage_result_assigns_tmdb_fields_including_native_title(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN_TMDB, source=Provider.TMDB)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.anilist_id is None
    assert fetched.tmdb_id == 209867
    assert fetched.title_romaji is None
    assert fetched.title_english == "Frieren: Beyond Journey's End"
    assert fetched.title_native == "葬送のフリーレン"
    assert fetched.synonyms == []
    assert fetched.source == "tmdb"


def test_set_screenshot_provider_id_sets_only_the_ids_column(session: Session) -> None:
    """Cross-provider screenshot resolution (ticket 8): identifying via
    Shikimori, then resolving a TMDB screenshot, must not touch the
    identification fields stage_result() sets — only tmdb_id changes."""
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game_service.stage_result(game, _FRIEREN_SHIKIMORI, source=Provider.SHIKIMORI)
    session.commit()

    game_service.set_screenshot_provider_id(game, _FRIEREN_TMDB)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.tmdb_id == 209867
    assert fetched.shikimori_id == 52991
    assert fetched.source == "shikimori"
    assert fetched.title_romaji == "Sousou no Frieren"
    assert fetched.title_russian == "Провожающая в последний путь Фрирен"
    assert fetched.synonyms == ["Frieren at the Funeral"]


def test_set_screenshot_provider_id_handles_each_provider_type(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.set_screenshot_provider_id(game, _FRIEREN_SHIKIMORI)
    assert game.shikimori_id == 52991

    game_service.set_screenshot_provider_id(game, _FRIEREN_TENRAI)
    assert game.tenrai_id == 52991

    game_service.set_screenshot_provider_id(game, _FRIEREN_TMDB)
    assert game.tmdb_id == 209867


def test_stage_manual_entry_assigns_the_typed_title_and_synonyms(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_manual_entry(
        game, title="Sousou no Frieren", synonyms=["Frieren", "Frieren at the Funeral"]
    )
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.SETUP
    assert fetched.source == "manual"
    assert fetched.title_english == "Sousou no Frieren"
    assert fetched.synonyms == ["Frieren", "Frieren at the Funeral"]
    assert fetched.anilist_id is None


_IDENTIFICATION_FIELDS = (
    "title_romaji",
    "title_english",
    "title_native",
    "title_russian",
    "synonyms",
    "anilist_id",
    "shikimori_id",
    "tenrai_id",
    "tmdb_id",
    "clue_metadata",
)

# A different anime from every _FRIEREN* fixture, with no Russian title
# and no ids in common — the shape that leaked a stale title in #198.
_K_ON_MOVIE = TMDBResult(
    tmdb_id=1234,
    title_romaji=None,
    title_english="K-On! The Movie",
    title_native=None,
    synonyms=["Eiga K-On!"],
)


def _identification_snapshot(game: Game) -> dict[str, object]:
    return {field: getattr(game, field) for field in _IDENTIFICATION_FIELDS}


def test_clear_identification_resets_every_title_synonym_and_provider_id(
    session: Session,
) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game_service.stage_result(game, _FRIEREN_SHIKIMORI, source=Provider.SHIKIMORI)
    game_service.set_screenshot_provider_id(game, _FRIEREN_TENRAI)
    game.anilist_id = 99
    game.tmdb_id = 209867
    game.title_native = "葬送のフリーレン"

    game_service.clear_identification(game)

    assert all(value is None for value in _identification_snapshot(game).values())


def test_stage_result_from_another_provider_drops_the_previous_picks_fields(
    session: Session,
) -> None:
    """Issue #198: re-identifying with a result that has no Russian
    title kept the earlier Shikimori pick's — shown as the RU preview's
    Title and still accepted as a correct /guess."""
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game_service.stage_result(game, _FRIEREN_SHIKIMORI, source=Provider.SHIKIMORI)

    game_service.stage_result(game, _K_ON_MOVIE, source=Provider.TMDB)

    assert game.title_russian is None
    assert game.shikimori_id is None
    assert game.tmdb_id == 1234
    assert game.clue_metadata is None
    assert game_service.display_title(game, "ru") == "K-On! The Movie"
    assert game_service.match_candidates(game) == ["K-On! The Movie", "Eiga K-On!"]


def test_stage_manual_entry_drops_the_previous_picks_fields(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)

    game_service.stage_manual_entry(game, title="K-On!", synonyms=["Keion"])

    assert game.anilist_id is None
    assert game.title_romaji is None
    assert game.title_native is None
    assert game.clue_metadata is None
    assert game_service.match_candidates(game) == ["K-On!", "Keion"]


def test_activate_game_sets_active_state_and_opens_the_turn(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.add(TurnState(id=1, next_starter_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
    game_service.activate_game(session, game)
    session.commit()

    fetched = session.get(Game, game.id)
    assert fetched is not None
    assert fetched.status == GameStatus.ACTIVE
    assert fetched.current_stage == PixelStage.STAGE_1
    assert fetched.wrong_guess_count == 0
    assert fetched.anilist_id == 99
    assert fetched.synonyms == ["Frieren"]

    turn_state = session.get(TurnState, 1)
    assert turn_state is not None
    assert turn_state.next_starter_id is None


def test_activate_game_creates_turn_state_row_if_missing(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
    game_service.activate_game(session, game)
    session.commit()

    turn_state = session.get(TurnState, 1)
    assert turn_state is not None
    assert turn_state.next_starter_id is None


def test_activate_game_schedules_the_timeout_two_days_out(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()
    before = datetime.now(UTC).replace(tzinfo=None)  # DATETIME columns round-trip as naive UTC

    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
    game_service.activate_game(session, game)
    session.commit()

    assert game.scheduled_end_at is not None
    delta_seconds = (game.scheduled_end_at - before).total_seconds()
    assert delta_seconds == pytest.approx(game_service.TIMEOUT_DURATION.total_seconds(), abs=5)


def test_activate_game_sets_the_initial_inactivity_deadlines(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()
    before = datetime.now(UTC).replace(tzinfo=None)  # DATETIME columns round-trip as naive UTC

    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)
    game_service.activate_game(session, game)
    session.commit()

    assert game.inactivity_nudge_at is not None
    assert game.inactivity_advance_at is not None
    nudge_delta = (game.inactivity_nudge_at - before).total_seconds()
    advance_delta = (game.inactivity_advance_at - before).total_seconds()
    assert nudge_delta == pytest.approx(game_service.INACTIVITY_NUDGE_DELAY.total_seconds(), abs=5)
    assert advance_delta == pytest.approx(
        game_service.INACTIVITY_ADVANCE_DELAY.total_seconds(), abs=5
    )


def _active_game(
    session: Session,
    *,
    stage: PixelStage = PixelStage.STAGE_1,
    wrong_guess_count: int = 0,
    total_guess_count: int = 0,
) -> Game:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = Game(
        starter_id=1,
        original_image=b"file123",
        status=GameStatus.ACTIVE,
        current_stage=stage,
        wrong_guess_count=wrong_guess_count,
        total_guess_count=total_guess_count,
        anilist_id=99,
        title_romaji="Sousou no Frieren",
        title_english="Frieren: Beyond Journey's End",
        synonyms=["Frieren"],
    )
    session.add(game)
    session.commit()
    return game


def _seed_stage_limit(session: Session, stage: PixelStage, wrong_guess_limit: int) -> None:
    """Seeds an explicit stage_config row so a test's expected threshold
    doesn't depend on whatever services/settings/stage_config.py's current
    DEFAULT_STAGE_CONFIG happens to be (which gets retuned often)."""
    session.add(StageConfig(stage=stage, target_width=100, wrong_guess_limit=wrong_guess_limit))
    session.commit()


def test_record_guess_correct_marks_the_game_won(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    outcome = game_service.record_guess(session, game, guesser_id=2, guess_text="frieren")
    session.commit()

    assert outcome is game_service.GuessOutcome.WON
    assert game.status == GameStatus.WON
    assert game.winner_id == 2

    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 1

    turn_state = session.get(TurnState, 1)
    assert turn_state is not None
    assert turn_state.next_starter_id == 2


def test_record_guess_matches_the_russian_title(session: Session) -> None:
    game = _active_game(session)
    game.title_russian = "Провожающая в последний путь Фрирен"
    session.add(Player(telegram_user_id=2))
    session.commit()

    outcome = game_service.record_guess(
        session, game, guesser_id=2, guess_text="Провожающая в последний путь Фрирен"
    )
    session.commit()

    assert outcome is game_service.GuessOutcome.WON


def test_record_guess_wrong_increments_the_counter_without_advancing(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_4, wrong_guess_count=3)
    _seed_stage_limit(session, PixelStage.STAGE_4, wrong_guess_limit=5)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.WRONG
    assert game.status == GameStatus.ACTIVE
    assert game.current_stage == PixelStage.STAGE_4
    assert game.wrong_guess_count == 4


def test_record_guess_advances_stage_when_a_stages_threshold_is_reached(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_4, wrong_guess_count=4)
    _seed_stage_limit(session, PixelStage.STAGE_4, wrong_guess_limit=5)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.status == GameStatus.ACTIVE
    assert game.current_stage == PixelStage.STAGE_5
    assert game.wrong_guess_count == 0


def test_record_guess_ends_unsolved_after_final_stage_exhaustion(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_5, wrong_guess_count=7)
    _seed_stage_limit(session, PixelStage.STAGE_5, wrong_guess_limit=8)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.UNSOLVED
    assert game.status == GameStatus.UNSOLVED


def test_record_guess_unsolved_arms_the_idle_autostart_backstop(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_5, wrong_guess_count=7)
    _seed_stage_limit(session, PixelStage.STAGE_5, wrong_guess_limit=8)

    outcome = game_service.record_guess(session, game, guesser_id=2, guess_text="wrong answer")

    assert outcome is game_service.GuessOutcome.UNSOLVED
    turn_state = turns.get_turn_state(session)
    assert turn_state is not None
    assert turn_state.autostart_deadline_at is not None


def test_record_guess_stage_1_advances_immediately_on_first_wrong_guess(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_1, wrong_guess_count=0)
    _seed_stage_limit(session, PixelStage.STAGE_1, wrong_guess_limit=1)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.current_stage == PixelStage.STAGE_2
    assert game.wrong_guess_count == 0


def test_record_guess_stage_2_advances_immediately_on_first_wrong_guess(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_2, wrong_guess_count=0)
    _seed_stage_limit(session, PixelStage.STAGE_2, wrong_guess_limit=1)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.current_stage == PixelStage.STAGE_3
    assert game.wrong_guess_count == 0


def test_record_guess_stage_3_stays_below_its_three_guess_threshold(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_3, wrong_guess_count=1)
    _seed_stage_limit(session, PixelStage.STAGE_3, wrong_guess_limit=3)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.WRONG
    assert game.current_stage == PixelStage.STAGE_3
    assert game.wrong_guess_count == 2


def test_record_guess_stage_3_advances_on_its_third_wrong_guess(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_3, wrong_guess_count=2)
    _seed_stage_limit(session, PixelStage.STAGE_3, wrong_guess_limit=3)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.current_stage == PixelStage.STAGE_4
    assert game.wrong_guess_count == 0


def test_clear_original_screenshot_nulls_the_file_id(session: Session) -> None:
    game = _active_game(session)

    game_service.clear_original_screenshot(game)
    session.commit()

    assert game.original_image is None


def test_record_guess_rejects_a_game_with_no_current_stage(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = Game(
        starter_id=1,
        original_image=b"file123",
        status=GameStatus.SETUP,
        current_stage=None,
    )
    session.add(game)
    session.commit()

    with pytest.raises(ValueError, match="current_stage"):
        game_service.record_guess(session, game, guesser_id=1, guess_text="anything")


def test_stage_progress_reports_stage_number_total_and_remaining(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_3, wrong_guess_count=1)
    _seed_stage_limit(session, PixelStage.STAGE_3, wrong_guess_limit=3)

    progress = game_service.stage_progress(session, game)

    assert progress.number == 3
    assert progress.total == 5
    assert progress.remaining == 2  # STAGE_3's limit is 3, minus 1 wrong guess so far
    assert progress.limit == 3


def test_stage_progress_reports_the_full_limit_on_a_freshly_entered_stage(
    session: Session,
) -> None:
    """remaining == limit right after an advance — what the stage-advance
    caption shows as "2/2"."""
    game = _active_game(session, stage=PixelStage.STAGE_3, wrong_guess_count=0)
    _seed_stage_limit(session, PixelStage.STAGE_3, wrong_guess_limit=2)

    progress = game_service.stage_progress(session, game)

    assert (progress.remaining, progress.limit) == (2, 2)


def test_stage_progress_rejects_a_game_with_no_current_stage(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = Game(
        starter_id=1,
        original_image=b"file123",
        status=GameStatus.SETUP,
        current_stage=None,
    )
    session.add(game)
    session.commit()

    with pytest.raises(ValueError, match="current_stage"):
        game_service.stage_progress(session, game)


def test_has_answer_to_reveal_is_true_for_an_active_game_with_its_image(session: Session) -> None:
    game = _active_game(session)

    assert game_service.has_answer_to_reveal(game) is True


def test_has_answer_to_reveal_is_false_for_a_setup_game(session: Session) -> None:
    """A SETUP round has never posted anything to the group topic, so
    there's no answer anyone is waiting on."""
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = Game(starter_id=1, original_image=b"file123", status=GameStatus.SETUP)
    session.add(game)
    session.commit()

    assert game_service.has_answer_to_reveal(game) is False


def test_has_answer_to_reveal_is_false_once_the_image_is_cleared(session: Session) -> None:
    """clear_original_screenshot() only ever runs on a game that has just
    reached a terminal outcome — every caller (guess.py, correct.py,
    jobs/timers.py) posts the reveal and drops the bytes in the same
    breath — so "the image is gone" and "the round is over" are one
    state, and the status half alone answers for both."""
    game = _active_game(session)
    game_service.force_unsolved(game, cause="test")
    game_service.clear_original_screenshot(game)

    assert game_service.has_answer_to_reveal(game) is False


def test_has_answer_to_reveal_does_not_load_the_deferred_image(session: Session) -> None:
    """models/game.py defers original_image so routine queries don't drag
    a multi-hundred-KB blob along; a bare `is not None` on it would
    force-load exactly that, to learn one bit. Same discipline
    _validate_guess applies on the /guess hot path.

    `unloaded` is the proof rather than a mock: the attribute is only
    absent from it once SQLAlchemy has actually fetched the column."""
    game_id = _active_game(session).id
    session.expunge_all()
    game = session.get(Game, game_id)
    assert game is not None
    assert "original_image" in inspect(game).unloaded  # deferred, as declared

    assert game_service.has_answer_to_reveal(game) is True

    assert "original_image" in inspect(game).unloaded


def test_force_win_sets_winner_and_hands_over_the_turn(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    game_service.force_win(session, game, winner_id=2)
    session.commit()

    assert game.status == GameStatus.WON
    assert game.winner_id == 2

    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 1

    turn_state = session.get(TurnState, 1)
    assert turn_state is not None
    assert turn_state.next_starter_id == 2


def test_force_unsolved_sets_the_status(session: Session) -> None:
    game = _active_game(session)

    game_service.force_unsolved(game, cause="test")
    session.commit()

    assert game.status == GameStatus.UNSOLVED


def test_win_schedules_turn_timers_for_the_winner(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    game_service.record_guess(session, game, guesser_id=2, guess_text="frieren")
    session.commit()

    turn_state = game_service.get_turn_state(session)
    assert turn_state is not None
    assert turn_state.next_starter_id == 2
    assert turn_state.reminder_at is not None
    assert turn_state.expiry_at is not None


def test_active_games_returns_only_active_status_games(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    session.add_all(
        [
            Game(starter_id=1, original_image=b"f", status=GameStatus.ACTIVE),
            Game(starter_id=1, original_image=b"f", status=GameStatus.WON),
            Game(starter_id=1, original_image=b"f", status=GameStatus.SETUP),
        ]
    )
    session.commit()

    active = game_service.active_games(session)

    assert len(active) == 1
    assert active[0].status == GameStatus.ACTIVE


def test_get_setup_game_for_starter_finds_the_pending_row(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    found = game_service.get_setup_game_for_starter(session, 1)

    assert found is not None
    assert found.id == game.id


def test_get_setup_game_for_starter_ignores_other_starters(session: Session) -> None:
    session.add_all([Player(telegram_user_id=1), Player(telegram_user_id=2)])
    session.commit()
    game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()

    assert game_service.get_setup_game_for_starter(session, 2) is None


def test_get_setup_game_for_starter_ignores_active_games(session: Session) -> None:
    game = _active_game(session)

    assert game_service.get_setup_game_for_starter(session, game.starter_id) is None


def test_record_guess_increments_total_guess_count_on_win(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    game_service.record_guess(session, game, guesser_id=2, guess_text="frieren")
    session.commit()

    assert game.total_guess_count == 1


def test_record_guess_increments_total_guess_count_on_wrong_guess(session: Session) -> None:
    game = _active_game(session)

    game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert game.total_guess_count == 1


def test_record_guess_total_guess_count_survives_a_stage_advance(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_4, wrong_guess_count=4, total_guess_count=4)
    _seed_stage_limit(session, PixelStage.STAGE_4, wrong_guess_limit=5)

    game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert game.wrong_guess_count == 0
    assert game.total_guess_count == 5


def test_reset_inactivity_clock_sets_both_deadlines_from_now(session: Session) -> None:
    game = _active_game(session)
    before = datetime.now(UTC)  # not committed/refetched, so still tz-aware unlike scheduled_end_at

    game_service.reset_inactivity_clock(session, game)

    assert game.inactivity_nudge_at is not None
    assert game.inactivity_advance_at is not None
    nudge_delta = (game.inactivity_nudge_at - before).total_seconds()
    advance_delta = (game.inactivity_advance_at - before).total_seconds()
    assert nudge_delta == pytest.approx(game_service.INACTIVITY_NUDGE_DELAY.total_seconds(), abs=5)
    assert advance_delta == pytest.approx(
        game_service.INACTIVITY_ADVANCE_DELAY.total_seconds(), abs=5
    )


def test_clear_inactivity_nudge_clears_only_the_nudge_deadline(session: Session) -> None:
    game = _active_game(session)
    game_service.reset_inactivity_clock(session, game)
    advance_at_before = game.inactivity_advance_at

    game_service.clear_inactivity_nudge(game)

    assert game.inactivity_nudge_at is None
    # Untouched — the auto-advance timer keeps counting toward its own
    # 6h deadline independently of the one-shot nudge.
    assert game.inactivity_advance_at == advance_at_before


def test_advance_stage_moves_to_the_next_stage_and_resets_wrong_guess_count(
    session: Session,
) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_2, wrong_guess_count=3)

    outcome = game_service.advance_stage(game, reason="test")

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.current_stage == PixelStage.STAGE_3
    assert game.wrong_guess_count == 0
    assert game.status == GameStatus.ACTIVE


def test_advance_stage_ends_unsolved_when_already_on_the_final_stage(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_5, wrong_guess_count=7)

    outcome = game_service.advance_stage(game, reason="test")

    assert outcome is game_service.GuessOutcome.UNSOLVED
    assert game.status == GameStatus.UNSOLVED
    assert game.current_stage == PixelStage.STAGE_5  # left as-is, only status changes


def test_advance_stage_raises_runtime_error_when_current_stage_is_none(
    session: Session,
) -> None:
    """Genuine internal-invariant guard (issue #117): every real caller
    (record_guess, jobs/timers.py's inactivity-advance callback) already
    checks current_stage before calling in, so this path is never
    reachable by a player — but it used to be a bare `assert`, silently
    stripped under `python -O`. Now it's a real RuntimeError."""
    game = _active_game(session)
    game.current_stage = None

    with pytest.raises(RuntimeError, match="no current_stage"):
        game_service.advance_stage(game, reason="test")


def test_record_guess_dispatches_to_hard_mode_without_raising_for_missing_stage(
    session: Session,
) -> None:
    # The regression this dispatch guard exists to prevent: a hard-mode
    # game's current_stage stays None forever (activate_game sets
    # hard_mode_turn instead — see below), so without the guard at the
    # top of record_guess, a hard-mode /guess would hit the
    # `current_stage is None` check further down and raise ValueError,
    # the same one test_record_guess_rejects_a_game_with_no_current_stage
    # above asserts for a genuinely-broken normal game.
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = Game(
        starter_id=1,
        status=GameStatus.ACTIVE,
        hard_mode=True,
        hard_mode_turn=1,
        current_stage=None,
        title_english="Frieren: Beyond Journey's End",
    )
    session.add(game)
    session.commit()

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.TURN_ADVANCED
    assert game.hard_mode_turn == 2


def test_force_win_awards_double_for_a_hard_mode_game(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.add(Player(telegram_user_id=2))
    session.commit()
    game = Game(
        starter_id=1,
        status=GameStatus.ACTIVE,
        hard_mode=True,
        hard_mode_turn=1,
        title_english="Frieren: Beyond Journey's End",
    )
    session.add(game)
    session.commit()

    game_service.force_win(session, game, winner_id=2)
    session.commit()

    assert game.status == GameStatus.WON
    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 2


def test_force_win_awards_single_for_a_normal_game(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    game_service.force_win(session, game, winner_id=2)
    session.commit()

    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 1


def test_win_default_award_is_one(session: Session) -> None:
    # Direct unit test on _win()'s own default, guarding force_win's
    # normal-mode branch above against a future accidental change to
    # the default itself.
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    state._win(session, game, winner_id=2)
    session.commit()

    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 1


def test_win_explicit_award_is_honored(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    state._win(session, game, winner_id=2, terms=state.WinTerms(award=5))
    session.commit()

    winner = session.get(Player, 2)
    assert winner is not None
    assert winner.wins == 5


def test_activate_game_sets_hard_mode_turn_and_leaves_current_stage_unset(
    session: Session,
) -> None:
    session.add(Player(telegram_user_id=1))
    session.add(TurnState(id=1, next_starter_id=1))
    session.commit()
    game = Game(starter_id=1, status=GameStatus.SETUP, hard_mode=True)
    session.add(game)
    session.commit()

    game_service.activate_game(session, game)
    session.commit()

    assert game.status == GameStatus.ACTIVE
    assert game.hard_mode_turn == 1
    assert game.current_stage is None


def test_activate_game_sets_current_stage_and_leaves_hard_mode_turn_unset_for_a_normal_game(
    session: Session,
) -> None:
    session.add(Player(telegram_user_id=1))
    session.add(TurnState(id=1, next_starter_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    session.commit()
    game_service.stage_result(game, _FRIEREN, source=Provider.ANILIST)

    game_service.activate_game(session, game)
    session.commit()

    assert game.status == GameStatus.ACTIVE
    assert game.current_stage == PixelStage.STAGE_1
    assert game.hard_mode_turn is None


def test_record_guess_wrong_guess_limit_hit_delegates_to_advance_stage(session: Session) -> None:
    # record_guess's own stage-exhaustion tests above already cover the
    # observable behavior; this just pins that it's the same advance_stage()
    # a future inactivity-advance job callback will call, not a second copy.
    game = _active_game(session, stage=PixelStage.STAGE_4, wrong_guess_count=4)
    _seed_stage_limit(session, PixelStage.STAGE_4, wrong_guess_limit=5)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="attack on titan")
    session.commit()

    assert outcome is game_service.GuessOutcome.STAGE_ADVANCED
    assert game.current_stage == PixelStage.STAGE_5


def test_reset_inactivity_clock_freezes_during_quiet_hours(
    session: Session, quiet_now: QuietHours
) -> None:
    game = _active_game(session)
    settings.set_quiet_hours(session, quiet_now)
    before = datetime.now(UTC)

    game_service.reset_inactivity_clock(session, game)

    window_end = quiet_hours.window_end_after(quiet_now, before)
    assert game.inactivity_advance_at is not None
    expected = window_end + game_service.INACTIVITY_ADVANCE_DELAY
    assert abs((game.inactivity_advance_at - expected).total_seconds()) < 5


def test_activate_game_freezes_the_timeout_during_quiet_hours(
    session: Session, quiet_now: QuietHours
) -> None:
    game = _active_game(session)
    settings.set_quiet_hours(session, quiet_now)
    before = datetime.now(UTC)

    game_service.activate_game(session, game)

    assert game.scheduled_end_at is not None
    expected = quiet_hours.add_active_time(quiet_now, before, game_service.TIMEOUT_DURATION)
    assert abs((game.scheduled_end_at - expected).total_seconds()) < 5


def test_create_setup_game_copies_turn_received_at(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.flush()
    turn_state = turns.set_next_starter(session, 1, reason="test")

    game = state.create_setup_game(session, starter_id=1)

    assert game.turn_received_at == turn_state.turn_received_at


def _assert_ended_between(game: Game, before: datetime, after: datetime) -> None:
    assert game.ended_at is not None
    # SQLite hands datetimes back naive; every timestamp here is UTC.
    ended_at = game.ended_at.replace(tzinfo=UTC)
    assert before <= ended_at <= after


def test_win_records_when_the_game_ended(session: Session) -> None:
    """Issue #239: ended_at sat in the schema from day one and was never
    written. Every win goes through _win()."""
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()
    assert game.ended_at is None

    before = datetime.now(UTC)
    game_service.force_win(session, game, winner_id=2)
    session.commit()

    _assert_ended_between(game, before, datetime.now(UTC))


def test_force_unsolved_records_when_the_game_ended(session: Session) -> None:
    game = _active_game(session)

    before = datetime.now(UTC)
    game_service.force_unsolved(game, cause="test")
    session.commit()

    _assert_ended_between(game, before, datetime.now(UTC))


def test_final_stage_exhaustion_records_when_the_game_ended(session: Session) -> None:
    game = _active_game(session, stage=PixelStage.STAGE_5, wrong_guess_count=7)

    before = datetime.now(UTC)
    game_service.advance_stage(game, reason="test")
    session.commit()

    _assert_ended_between(game, before, datetime.now(UTC))


@pytest.mark.parametrize(("lang", "expected"), [("en", "\n🎲 Game #42"), ("ru", "\n🎲 Игра #42")])
def test_game_id_line(lang: str, expected: str) -> None:
    assert game_service.game_id_line(42, lang) == expected


def test_record_guess_logs_each_guess(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.flush()
    game_service.record_guess(session, game, guesser_id=2, guess_text="definitely wrong")
    row = session.scalars(
        select(GameGuess).where(GameGuess.game_id == game.id).order_by(GameGuess.id.desc())
    ).first()
    assert row is not None
    assert (row.player_id, row.text, row.stage, row.correct) == (2, "definitely wrong", 1, False)


def test_wrong_guess_stores_its_partial_reveal(session: Session) -> None:
    game = _active_game(session)
    game.title_romaji = "Sousou no Frieren"
    game.title_english = None
    game.synonyms = []
    game_service.record_guess(session, game, guesser_id=2, guess_text="frieren something")
    latest = guesses.latest(session, game.id)
    assert latest is not None
    assert latest.partial_reveal == "_ _ _ _ _ _   _ _   Frieren"


def test_a_voting_game_blocks_starting_a_new_one(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.flush()
    session.add(Game(starter_id=1, status=GameStatus.VOTING, hard_mode=True))
    session.flush()
    assert game_service.active_or_setup_game(session) is not None
    assert not game_service.can_start(session, 5)


def test_win_without_hand_turn_leaves_the_next_starter_alone(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()

    state._record_win(session, game, winner_id=2)

    turn_state = game_service.get_turn_state(session)
    assert turn_state is None or turn_state.next_starter_id != 2


def test_win_keeps_an_already_set_ended_at(session: Session) -> None:
    game = _active_game(session)
    session.add(Player(telegram_user_id=2))
    session.commit()
    earlier = datetime(2020, 1, 1, tzinfo=UTC)
    game.ended_at = earlier

    state._win(session, game, winner_id=2)

    assert game.ended_at == earlier


def test_activate_game_stamps_activated_at(session: Session) -> None:
    game = _active_game(session)
    game.status = GameStatus.SETUP
    before = datetime.now(UTC)

    game_service.activate_game(session, game)

    assert game.activated_at is not None
    assert game.activated_at >= before


def test_clear_identification_resets_numbers_matter(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game.numbers_matter = True

    game_service.clear_identification(game)

    assert game.numbers_matter is None


def test_clear_identification_resets_anime_tags(session: Session) -> None:
    session.add(Player(telegram_user_id=1))
    session.commit()
    game = game_service.create_setup_game(session, starter_id=1, original_image=b"file123")
    game.anime_tags = [{"kind": "genre", "name": "Romance", "mal_id": 22}]

    game_service.clear_identification(game)

    assert game.anime_tags is None


def test_record_guess_ignores_numbers_by_default(session: Session) -> None:
    game = _active_game(session)
    game.title_english = "91 Days"
    session.add(Player(telegram_user_id=2))
    session.commit()

    outcome = game_service.record_guess(session, game, guesser_id=2, guess_text="days")

    assert outcome is game_service.GuessOutcome.WON


def test_record_guess_keeps_numbers_when_they_matter(session: Session) -> None:
    game = _active_game(session)
    game.title_english = "91 Days"
    game.numbers_matter = True
    session.add(Player(telegram_user_id=2))
    session.commit()

    assert (
        game_service.record_guess(session, game, guesser_id=2, guess_text="days")
        is not game_service.GuessOutcome.WON
    )
    assert (
        game_service.record_guess(session, game, guesser_id=2, guess_text="91 days")
        is game_service.GuessOutcome.WON
    )


def test_numbers_question_is_asked_once_for_a_number_heavy_title(session: Session) -> None:
    game = _active_game(session)
    game.title_english = "91 Days"
    assert game_service.should_ask_if_numbers_matter(game)
    game.numbers_matter = False
    assert not game_service.should_ask_if_numbers_matter(game)


def test_numbers_question_is_not_asked_for_titles_with_enough_letters(session: Session) -> None:
    game = _active_game(session)
    game.title_english = "Mob Psycho 100"
    assert not game_service.should_ask_if_numbers_matter(game)
    assert game_service.titles_have_numbers(game)


def test_synonyms_alone_never_count_as_numbered_titles(session: Session) -> None:
    game = _active_game(session)
    game.synonyms = ["MP100"]
    assert not game_service.titles_have_numbers(game)
    assert not game_service.should_ask_if_numbers_matter(game)


def _armed_game(session: Session, *, stage: PixelStage = PixelStage.STAGE_1) -> Game:
    game = _active_game(session, stage=stage)
    consumables.add(session, 1, ConsumableKind.OFUDA, "test")
    session.add(ArmedOfuda(player_id=1, game_id=game.id, armed_at=datetime.now(UTC)))
    session.commit()
    return game


def test_forgiven_miss_does_not_count(session: Session) -> None:
    _seed_stage_limit(session, PixelStage.STAGE_1, wrong_guess_limit=2)
    game = _armed_game(session)

    first = game_service.record_guess(session, game, guesser_id=1, guess_text="nope")
    assert first is game_service.GuessOutcome.FORGIVEN
    assert (game.wrong_guess_count, game.total_guess_count) == (0, 1)
    second = game_service.record_guess(session, game, guesser_id=1, guess_text="nope")
    assert second is game_service.GuessOutcome.WRONG
    assert game.wrong_guess_count == 1


def test_forgiven_miss_on_the_last_stage_keeps_the_round_alive(session: Session) -> None:
    _seed_stage_limit(session, PixelStage.STAGE_5, wrong_guess_limit=2)
    game = _armed_game(session, stage=PixelStage.STAGE_5)
    game.wrong_guess_count = 1

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="nope")

    assert outcome is game_service.GuessOutcome.FORGIVEN
    assert game.status == GameStatus.ACTIVE
    assert game.current_stage == PixelStage.STAGE_5


def test_a_correct_guess_leaves_the_ofuda_armed(session: Session) -> None:
    game = _armed_game(session)

    outcome = game_service.record_guess(session, game, guesser_id=1, guess_text="frieren")

    assert outcome is game_service.GuessOutcome.WON
    assert consumables.count(session, 1, ConsumableKind.OFUDA) == 1
