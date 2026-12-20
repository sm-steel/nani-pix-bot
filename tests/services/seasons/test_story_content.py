import pytest

from nani_pix_bot.services.seasons import story_content


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_scenes_have_short_dialogue_and_runtime_asset_keys(lang):
    scenes = [story_content.scene(n, lang) for n in range(1, 10)]
    assert all(3 <= len(scene.lines) <= 6 for scene in scenes)
    assert len({scene.title for scene in scenes}) == 9
    assert scenes[-1].asset == "story/09.webp"
    assert len({scene.asset for scene in scenes}) == 9
