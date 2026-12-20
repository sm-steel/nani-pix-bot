from io import BytesIO

import pytest
from PIL import Image, ImageChops, ImageColor

from nani_pix_bot.services.rooms.catalogue import (
    FURNITURE,
    TRUE_ENDING_ART,
    TRUE_ENDING_PHOTO,
    Slot,
)
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT
from nani_pix_bot.services.rooms.render import (
    ANCHORS,
    SIZE,
    PetArt,
    room_image,
)


@pytest.mark.parametrize("size", [(1, 200), (200, 1), (64, 64), (90, 60)])
def test_posters_contain_without_cropping(size):
    images = {"poster": Image.new("RGBA", size, "red")}
    layout = {**DEFAULT_LAYOUT, Slot.POSTER_1: "old/card"}
    room = room_image(layout, {"old/card": "poster"}, None, images.get)
    blank = room_image(DEFAULT_LAYOUT, {}, None, images.get)
    with Image.open(BytesIO(room)) as poster, Image.open(BytesIO(blank)) as default:
        bounds = ImageChops.difference(poster, default).getbbox()
    assert bounds is not None
    left, top, right, bottom = bounds
    x, y, width, height = ANCHORS[Slot.POSTER_1]
    assert x <= left < right <= x + width
    assert y <= top < bottom <= y + height
    assert right - left == width or bottom - top == height


def test_registered_layers_and_pet_accessory_are_fresh():
    images = {item.asset_key: Image.new("RGBA", SIZE) for item in FURNITURE.values()}
    light = FURNITURE[DEFAULT_LAYOUT[Slot.LIGHT]]
    images[light.asset_key].putpixel((0, 0), (12, 45, 70, 255))
    images["pet"] = Image.new("RGBA", (30, 30), "white")
    images["accessory"] = Image.new("RGBA", (30, 30), "red")
    pet = PetArt("pet", "accessory")
    rendered = room_image(DEFAULT_LAYOUT, {}, pet, images.get)
    assert rendered == room_image(DEFAULT_LAYOUT, {}, pet, images.get)
    with Image.open(BytesIO(rendered)) as image:
        assert image.getpixel((0, 0)) == (12, 45, 70)
    del images["accessory"]
    assert rendered != room_image(DEFAULT_LAYOUT, {}, pet, images.get)
    assert room_image(DEFAULT_LAYOUT, {}, pet, images.get) != room_image(
        DEFAULT_LAYOUT, {}, None, images.get
    )


def test_every_furnishing_path_works_with_registered_layers():
    def assets(key):
        image = Image.new("RGBA", SIZE)
        if key == selected.asset_key:
            image.putpixel((0, 0), (255, 0, 0, 255))
        return image

    busy = {item.slot: item.item_id for item in FURNITURE.values()}
    for selected in FURNITURE.values():
        for base in (DEFAULT_LAYOUT, busy):
            layout = {**base, selected.slot: selected.item_id}
            with Image.open(BytesIO(room_image(layout, {}, None, assets))) as image:
                assert image.getpixel((0, 0)) == (255, 0, 0)


def test_fully_decorated_room_places_historic_art_and_frames_true_ending():
    displays = {
        Slot.POSTER_1: ("old/album_card.01", "seasons/old/album/01.webp", "red"),
        Slot.POSTER_2: (TRUE_ENDING_PHOTO, TRUE_ENDING_ART, "blue"),
        Slot.PORTRAIT: ("old/portrait.signed", "seasons/old/friends/signed.webp", "green"),
        Slot.TROPHY_1: ("old/trophy.first", "seasons/old/trophies/first.png", "purple"),
        Slot.TROPHY_2: ("old/trophy.second", "seasons/old/trophies/second.png", "orange"),
    }
    layout = DEFAULT_LAYOUT | {slot: item for slot, (item, _, _) in displays.items()}
    keys = {item: key for item, key, _ in displays.values()}
    images = {key: Image.new("RGBA", (90, 60), color) for _, key, color in displays.values()}
    images["pet.png"] = Image.new("RGBA", (40, 40), "pink")
    images["accessory.png"] = Image.new("RGBA", (20, 20), "yellow")
    pet = PetArt("pet.png", "accessory.png")
    rendered = room_image(layout, keys, pet, images.get)
    assert rendered == room_image(dict(layout), keys, pet, images.get)
    with Image.open(BytesIO(rendered)) as image:
        for slot, (_, _, color) in displays.items():
            x, y, width, height = ANCHORS[slot]
            assert image.getpixel((x + width // 2, y + height // 2)) == ImageColor.getrgb(color)
        x, y, _, height = ANCHORS[Slot.POSTER_2]
        edge = image.getpixel((x, y + height // 2))
        assert isinstance(edge, tuple)
        assert edge[0] > 100
        x, y, width, height = ANCHORS[Slot.PET]
        assert image.getpixel((x + width // 2, y + height // 2)) == (255, 255, 0)
