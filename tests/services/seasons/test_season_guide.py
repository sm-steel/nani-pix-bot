import re
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from nani_pix_bot.commands.helpers import rich
from nani_pix_bot.seasons import registry
from nani_pix_bot.services.seasons import season_guide
from nani_pix_bot.services.seasons.season_guide import GUIDE_URL

RUNS = registry.discover("nani_pix_bot.seasons.runs")
YOKAI = RUNS["yokai_1"]
SAKURA = RUNS["sakura_1"]
NEW_YEAR = RUNS["newyear_1"]
DEMO = registry.discover("tests.seasons.fake_runs")["demo_1"]  # no optional mechanics
DOCS = Path(__file__).parents[3] / "docs" / "site" / "src" / "content" / "docs"
LINK = re.compile(r"\]\((https://[^)]+)\)")


def _guide(run=YOKAI, lang="EN", *, started=True) -> str:
    return season_guide.markdown(run, lang, started=started)


@pytest.mark.parametrize("lang", ["EN", "RU"])
@pytest.mark.parametrize("started", [True, False])
def test_every_link_points_at_a_real_guide_page(lang, started) -> None:
    links = LINK.findall(_guide(lang=lang, started=started))
    assert links
    for url in links:
        assert url.startswith(GUIDE_URL)
        path = url.removeprefix(GUIDE_URL).split("#")[0].strip("/")
        assert (DOCS / f"{path}.mdx").is_file(), url
        assert ("/ru/" in url) == (lang == "RU"), url


@pytest.mark.parametrize(("lang", "localized"), [("EN", ""), ("RU", "ru/")])
@pytest.mark.parametrize("started", [True, False])
def test_new_year_announcements_use_the_localized_marathon_page(lang, localized, started) -> None:
    text = _guide(NEW_YEAR, lang, started=started)
    expected = f"{GUIDE_URL}{localized}seasons/one-more-episode/"
    assert set(LINK.findall(text)) == {expected}
    assert (DOCS / f"{localized}seasons/one-more-episode.mdx").is_file()


@pytest.mark.parametrize(
    ("lang", "teaser", "start", "features"),
    [
        (
            "EN",
            "getting the clubroom ready",
            "have opened the clubroom",
            ("next scene", "Sleepy Glitches", "ending cards", "envelopes"),
        ),
        (
            "RU",
            "готовят клубную комнату",
            "открыли клубную комнату",
            ("следующую сцену", "сонный сбой", "финальных кадров", "конверты"),
        ),
    ],
)
@pytest.mark.parametrize("started", [True, False])
def test_new_year_guide_introduces_the_club_without_revealing_the_ending(
    lang, teaser, start, features, started
) -> None:
    text = _guide(NEW_YEAR, lang, started=started)
    assert (start if started else teaser) in text
    assert (teaser if started else start) not in text
    for feature in features:
        assert feature in text
    for command in ("/marathon", "/clubroom", "/album", "/friends", "/gifts"):
        assert command in text
    assert "30%" in text
    assert "\N{MULTIPLICATION SIGN}2" in text
    assert "\N{MULTIPLICATION SIGN}3" in text
    assert "| ---" not in text
    assert "True Ending" not in text
    assert "Истинный финал" not in text


@pytest.mark.parametrize("run", [SAKURA, YOKAI], ids=["sakura", "yokai"])
@pytest.mark.parametrize("lang", ["EN", "RU"])
@pytest.mark.parametrize("started", [True, False])
def test_older_seasons_keep_their_earnings_table_and_skip_new_year_commands(
    run, lang, started
) -> None:
    text = _guide(run, lang, started=started)
    xp = f"{run.xp.win_by_stage[0]} → {run.xp.win_by_stage[-1]}"
    assert f"| {xp} | {run.coins.win} |" in text
    assert "seasons/season-pass/" in text
    assert "/seasonpass" in text
    for command in ("/marathon", "/clubroom", "/album", "/friends", "/gifts"):
        assert command not in text


@pytest.mark.parametrize("lang", ["EN", "RU"])
def test_every_mechanic_of_the_run_gets_its_section(lang) -> None:
    text = _guide(lang=lang)
    for page in (
        "seasons/season-pass/",
        "seasons/haunted-rounds/",
        "seasons/hundred-candles/",
        "seasons/hexes/",
        "seasons/omikuji-and-charms/",
        "seasons/yokai-night/",
    ):
        assert page in text, page


def test_a_run_without_mechanics_skips_their_sections() -> None:
    text = _guide(DEMO)
    for page in ("haunted-rounds", "hundred-candles", "hexes", "omikuji-and-charms"):
        assert page not in text, page
    for command in ("/hex", "/omikuji", "/candles", "/inventory"):
        assert command not in text, command
    assert "/seasonpass" in text


def test_the_numbers_come_from_the_run() -> None:
    text = _guide()
    for rule in YOKAI.hexes:
        assert f"| {rule.price} |" in text
    total = sum(o.weight for o in YOKAI.omikuji)
    for outcome in YOKAI.omikuji:
        assert f"| {outcome.weight * 100 // total}% |" in text
    assert f"| {YOKAI.coins.win} |" in text
    assert YOKAI.group_goal is not None
    assert f"{YOKAI.group_goal.contributor_coins} 🪙" in text


def test_the_boss_coin_multiplier_includes_the_haunting() -> None:
    assert YOKAI.group_goal is not None
    assert YOKAI.haunt is not None
    total = YOKAI.group_goal.boss_coin_multiplier * YOKAI.haunt.coin_multiplier
    assert f"\N{MULTIPLICATION SIGN}{total} 🪙" in _guide()


def test_teaser_and_start_open_differently() -> None:
    teaser, start = _guide(started=False), _guide(started=True)
    assert teaser.splitlines()[0] != start.splitlines()[0]


def test_only_the_teaser_states_the_gate_since_the_start_caption_already_does() -> None:
    assert YOKAI.gate is not None
    rule = YOKAI.gate.description["EN"]
    assert rule in _guide(started=False)
    assert rule not in _guide(started=True)


def test_the_run_name_is_escaped() -> None:
    run = replace(YOKAI, names={"EN": "Night (beta).", "RU": "Ночь"})
    assert "Night \\(beta\\)\\." in _guide(run)


@pytest.mark.parametrize("lang", ["EN", "RU"])
@pytest.mark.parametrize("started", [True, False])
@pytest.mark.parametrize("run", [SAKURA, YOKAI, NEW_YEAR], ids=["sakura", "yokai", "newyear"])
def test_the_guide_fits_telegram_rich_and_plain_text_limits(run, lang, started) -> None:
    text = _guide(run, lang, started=started)
    assert len(text.encode("utf-8")) <= rich.RICH_LIMIT
    assert len(text.encode("utf-16-le")) // 2 <= rich.TEXT_LIMIT


def _blocks_are_separated(text: str) -> bool:
    """Lines only touch inside a table: everything else (heading, paragraph,
    link, the table itself) stands apart with a blank line, or the rich
    message's markdown runs it into one paragraph and a table after a
    sentence shows as raw `|` text (issue #487)."""
    lines = text.splitlines()
    for above, below in pairwise(lines):
        if above and below and not (above.startswith("|") and below.startswith("|")):
            return False
    return True


@pytest.mark.parametrize("lang", ["EN", "RU"])
@pytest.mark.parametrize("started", [True, False])
@pytest.mark.parametrize("run", [YOKAI, NEW_YEAR], ids=["yokai", "newyear"])
def test_every_block_stands_apart_with_a_blank_line(run, lang, started) -> None:
    assert _blocks_are_separated(_guide(run, lang, started=started))


def test_a_table_after_a_sentence_gets_its_blank_line() -> None:
    lines = _guide().splitlines()
    for index, line in enumerate(lines):
        if line.startswith("|") and not lines[index - 1].startswith("|"):
            assert lines[index - 1] == "", line
