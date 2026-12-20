from datetime import date
from io import BytesIO

from PIL import Image, ImageChops

from nani_pix_bot.services.rooms.catalogue import FURNITURE, Slot
from nani_pix_bot.services.rooms.clubroom import STAGES, ClubroomProgress, clubroom_scene
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT
from nani_pix_bot.services.rooms.render import (
    SIZE,
    clubroom_image,
    load_asset,
    room_image,
)


def test_packaged_furniture_layers_and_composed_room():
    for item in FURNITURE.values():
        layer = load_asset(item.asset_key)
        assert layer is not None, item.asset_key
        assert layer.size == SIZE
        assert layer.mode == "RGBA"
        assert layer.getchannel("A").getbbox() is not None
    starter = room_image(DEFAULT_LAYOUT, {}, None)
    busy = {item.slot: item.item_id for item in FURNITURE.values()}
    furnished = room_image(busy, {}, None)
    with Image.open(BytesIO(starter)) as default, Image.open(BytesIO(furnished)) as decorated:
        assert default.size == decorated.size == SIZE
        assert ImageChops.difference(default, decorated).getbbox() is not None
    assert furnished == room_image(dict(busy), {}, None)


def test_packaged_natural_stages_are_distinct():
    day = date(2027, 1, 10)
    captures = set()
    for stage in STAGES:
        scene = clubroom_scene(ClubroomProgress(stage), day)
        assert scene.stage == stage
        art = load_asset(scene.background_key)
        assert art is not None
        assert art.size == SIZE
        captures.add(clubroom_image(scene, 0))
    assert len(captures) == len(STAGES)


def test_patron_wall_and_floor_layers_meet_at_the_art_registration_line():
    paths = {
        Slot.WALLPAPER: (0, 0, 1600, 530),
        Slot.FLOOR: (0, 530, 1600, 900),
    }
    for item in FURNITURE.values():
        if item.slot in paths:
            layer = load_asset(item.asset_key)
            assert layer is not None
            assert layer.getchannel("A").getbbox() == paths[item.slot]
