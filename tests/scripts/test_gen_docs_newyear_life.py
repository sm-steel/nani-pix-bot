import json
from pathlib import Path

from PIL import Image

from nani_pix_bot.services import i18n
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT
from nani_pix_bot.services.rooms.render import room_image
from nani_pix_bot.services.seasons.ending_album import ALBUM
from scripts import gen_docs_newyear_life


def test_room_previews_use_the_production_room_compositor() -> None:
    views = gen_docs_newyear_life.room_previews()
    assert set(views) == {
        "newyear-room-starter.webp",
        "newyear-room-furnished.webp",
        "newyear-clubroom-opening.webp",
        "newyear-clubroom-glitch.webp",
    }
    assert views["newyear-room-starter.webp"] == room_image(DEFAULT_LAYOUT, {}, None)
    assert len(set(views.values())) == 4


def test_generate_exports_the_room_views_and_six_ordered_bilingual_sets(tmp_path: Path) -> None:
    gen_docs_newyear_life.generate(tmp_path)
    index = json.loads((tmp_path / "newyear-album.json").read_text(encoding="utf-8"))
    descriptions = json.loads(gen_docs_newyear_life.ALBUM_DESCRIPTIONS.read_text(encoding="utf-8"))
    assert len(index) == len(ALBUM) == 6
    for group, entry in zip(ALBUM, index, strict=True):
        assert entry["title"] == {
            lang: i18n.t(f"album.set.{group.key}", lang) for lang in ("en", "ru")
        }
        assert len(entry["cards"]) == len(group.cards) == 6
        for card, preview in zip(group.cards, entry["cards"], strict=True):
            assert preview["image"] == f"newyear-card-{card.number:02}.webp"
            assert preview["title"] == {
                lang: i18n.t(f"album.card.{card.number}", lang) for lang in ("en", "ru")
            }
            assert preview["description"] == descriptions[f"{card.number:02}"]
            with Image.open(tmp_path / preview["image"]) as image:
                assert image.size == (480, 270)
                assert image.format == "WEBP"
                image.verify()
    for name in gen_docs_newyear_life.room_previews():
        with Image.open(tmp_path / name) as image:
            assert image.size == (1200, 675)
            image.verify()


def test_album_descriptions_are_distinct_bilingual_scene_text() -> None:
    descriptions = json.loads(gen_docs_newyear_life.ALBUM_DESCRIPTIONS.read_text(encoding="utf-8"))
    cards = [card for group in ALBUM for card in group.cards]
    assert set(descriptions) == {f"{card.number:02}" for card in cards}
    assert all(set(localized) == {"en", "ru"} for localized in descriptions.values())
    for lang in ("en", "ru"):
        titles = {i18n.t(f"album.card.{card.number}", lang) for card in cards}
        scenes = {localized[lang] for localized in descriptions.values()}
        assert len(scenes) == len(cards)
        assert all(scene.strip() for scene in scenes)
        assert scenes.isdisjoint(titles)
