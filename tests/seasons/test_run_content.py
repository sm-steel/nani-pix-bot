from dataclasses import replace

from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.seasons.content import ContentEntry, ContentMilestone, RunContent, WeightedContent
from nani_pix_bot.seasons.definition import run_problems
from tests.seasons.fake_runs.demo_1 import RUN

_ENTRY = ContentEntry("chapter_1", {"EN": "Opening", "RU": "Начало"}, "story/01.webp")
_CONTENT = RunContent(
    (_ENTRY,),
    (ContentMilestone(0, _ENTRY.key),),
    {"album": (WeightedContent(_ENTRY.key, 1),)},
    {_ENTRY.key: ("host_frame.border",)},
)


def test_valid_content_references() -> None:
    assert run_problems(replace(RUN, content=_CONTENT)) == []


def test_bad_keys_weights_and_milestone_order() -> None:
    bad = replace(
        _CONTENT,
        entries=(replace(_ENTRY, names={"EN": ""}, asset="../story.webp"), _ENTRY),
        milestones=(ContentMilestone(1, "missing"), ContentMilestone(0, _ENTRY.key)),
        drops={"album": (WeightedContent("missing", 0),)},
        rewards={_ENTRY.key: ("missing", "missing")},
    )
    problems = run_problems(replace(RUN, content=bad))
    for wanted in (
        "en and ru",
        "invalid asset",
        "entries: duplicate",
        "increasing thresholds",
        "milestones: unknown",
        "positive weights",
        "drop 'album': unknown",
        "rewards: unknown",
        "rewards: duplicate",
    ):
        assert any(wanted in problem for problem in problems), wanted


def test_content_reward_checks_item_source() -> None:
    items = tuple(
        replace(item, sources=frozenset({ItemSource.SHOP}))
        if item.key == "host_frame.border"
        else item
        for item in RUN.items
    )
    assert any(
        "acquisition path" in p for p in run_problems(replace(RUN, content=_CONTENT, items=items))
    )
