from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from scripts.ny27_art import roomart
from scripts.ny27_art.manifest import CLUB, MASCOT, NANI
from scripts.ny27_art.roomart import (
    _write_exports,
    export_room,
)
from scripts.ny27_art.roomart_manifest import (
    CANVAS,
    FURNITURE_ORDER,
    RUNTIME,
    WALL_END,
    request_manifest,
    room_jobs,
)
from scripts.ny27_art.roomart_review import _read_runtime, _review_tiles


def _job(key):
    return next(job for job in room_jobs() if job.key == key)


def _png(image):
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def _screen_sheet():
    sheet = Image.new("RGBA", (1536, 1024))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((110, 150, 360, 370), fill="#556688")
    draw.rectangle((910, 180, 1220, 330), fill="#de8844")
    draw.rectangle((194, 655, 556, 849), fill="#28aaad")
    return sheet


def test_manifest_covers_runtime_contract():
    manifest = request_manifest(room_jobs())
    requests = manifest["requests"]
    outputs = [
        Path(path).relative_to(RUNTIME).as_posix()
        for request in requests
        for path in request["outputs"]
    ]
    assert len(outputs) == len(set(outputs)) == 51
    assert sum(path.startswith("rooms/") for path in outputs) == 42
    assert [path for path in outputs if path.startswith("clubroom/")] == [
        f"clubroom/{stage}.webp" for stage in (0, 10, 25, 40, 60, 80, 100, 125, 150)
    ]
    assert {request["model"] for request in requests} == {"gpt-image-2.6-sunburst"}
    assert manifest["room_anchors"]["pet"] == (1130, 645, 290, 190)
    assert manifest["club_pet_anchors"][-1] == (1105, 685, 260, 145)


def test_cast_jobs_take_canonical_references():
    assert _job("clubroom/0").references == ()
    for stage in (10, 25, 40, 60, 80, 100, 125, 150):
        refs = _job(f"clubroom/{stage}").references
        assert refs[0] == Path(".ny27-art/candidates/clubroom/0.png")
        expected = {*NANI, CLUB / "lineup.png", CLUB / "hina/master.png", CLUB / "rei/master.png"}
        if stage != 60:
            expected.add(CLUB / "souta/master.png")
        if stage == 125:
            expected.update(
                MASCOT / "companions" / key / "master.png"
                for key in ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")
            )
        assert set(refs[1:]) == expected


def test_room_art_matches_renderer_when_integrated():
    catalogue = pytest.importorskip("nani_pix_bot.services.rooms.catalogue")
    render = pytest.importorskip("nani_pix_bot.services.rooms.render")
    clubroom = pytest.importorskip("nani_pix_bot.services.rooms.clubroom")
    manifest = request_manifest(room_jobs())
    paths = {
        Path(path).relative_to(RUNTIME).as_posix()
        for request in manifest["requests"]
        for path in request["outputs"]
    }
    assert paths == (
        {item.asset_key for item in catalogue.FURNITURE.values()}
        | {f"clubroom/{stage}.webp" for stage in clubroom.STAGES}
    )
    assert manifest["canvas"] == render.SIZE
    assert manifest["room_anchors"] == render.ANCHORS
    assert manifest["club_pet_anchors"] == render.CLUB_PET_ANCHORS
    assert manifest["club_trophy_anchors"] == render.CLUB_TROPHY_ANCHORS
    catalogue_items = tuple(catalogue.FURNITURE.values())
    slots = {item.slot for item in catalogue_items}
    assert tuple(slot for slot in render.ROOM_LAYER_ORDER if slot in slots) == FURNITURE_ORDER
    assert sum(not (item.price or item.participations) for item in catalogue_items) == 10
    assert sum(bool(item.price) for item in catalogue_items) == 12
    assert sum(bool(item.participations) for item in catalogue_items) == 20


def test_surface_layers_join_without_a_seam():
    wall = _job("rooms/wallpaper/cream")
    floor = _job("rooms/floor/wood")
    wall_data = _png(Image.new("RGB", (1536, 1024), "#ffeede"))
    floor_data = _png(Image.new("RGB", (1536, 1024), "#644627"))
    with (
        Image.open(BytesIO(export_room(wall, wall_data)[wall.output])) as first,
        Image.open(BytesIO(export_room(floor, floor_data)[floor.output])) as second,
    ):
        assert first.mode == second.mode == "RGBA"
        assert first.size == second.size == CANVAS
        assert first.getpixel((800, WALL_END)) == (0, 0, 0, 0)
        assert second.getpixel((800, WALL_END - 1)) == (0, 0, 0, 0)
        joined = Image.alpha_composite(first, second)
        assert joined.getchannel("A").getextrema() == (255, 255)
        assert joined.getpixel((800, WALL_END - 1)) == (255, 238, 222, 255)
        assert joined.getpixel((800, WALL_END)) == (100, 70, 39, 255)


def test_floor_source_crop_excludes_the_painted_wall():
    floor = _job("rooms/floor/wood")
    source = Image.new("RGB", (1536, 1024), "#9f7d96")
    ImageDraw.Draw(source).rectangle((0, 675, 1535, 1023), fill="#634e35")
    result = export_room(floor, _png(source), floor_start=675)
    with Image.open(BytesIO(result[floor.output])) as image:
        assert image.getpixel((800, WALL_END - 1)) == (0, 0, 0, 0)
        assert image.getpixel((800, WALL_END)) == (99, 78, 53, 255)


def test_sheet_registers_subjects_to_the_same_slot():
    source = _screen_sheet()
    ImageDraw.Draw(source).rectangle((768, 512, 1535, 1023), fill=(20, 20, 20, 7))
    result = export_room(_job("room-sheets/screen"), _png(source))
    assert [path.stem for path in result] == ["crt", "projector", "widescreen"]
    for data in result.values():
        with Image.open(BytesIO(data)) as image:
            assert image.mode == "RGBA"
            assert image.size == CANVAS
            bounds = image.getbbox()
            assert bounds is not None
            left, top, right, bottom = bounds
            assert 338 <= left < right <= 705
            assert top >= 348
            assert bottom == 545
            assert abs(left + right - (338 + 705)) <= 1


@pytest.mark.parametrize(
    ("rect", "fill", "message"),
    [
        ((0, 0, 120, 130), "#ffffff", "gutter"),
        ((1010, 610, 1090, 700), "#ffffff", "unused cell"),
        ((0, 0, 767, 511), (0, 0, 0, 0), "empty"),
    ],
)
def test_sheet_rejects_malformed_cells(rect, fill, message):
    source = _screen_sheet()
    ImageDraw.Draw(source).rectangle(rect, fill=fill)
    with pytest.raises(ValueError, match=message):
        export_room(_job("room-sheets/screen"), _png(source))


def test_clubroom_export_checks_opacity_and_format():
    job = _job("clubroom/0")
    with pytest.raises(ValueError, match="requires one"):
        export_room(job, _png(Image.new("RGB", (1600, 900))))
    with pytest.raises(ValueError, match="must be opaque"):
        export_room(job, _png(Image.new("RGBA", (1536, 1024))))
    result = export_room(job, _png(Image.new("RGBA", (1536, 1024), (80, 77, 101, 240))))
    with Image.open(BytesIO(result[job.output])) as image:
        assert (image.size, image.mode, image.format) == (CANVAS, "RGB", "WEBP")


def test_review_reports_missing_runtime_pack(tmp_path):
    with pytest.raises(ValueError, match=r"missing room art: .*rooms/wallpaper/cream.png"):
        _read_runtime(tmp_path)


def test_generation_checks_references_before_calling_platform(tmp_path, monkeypatch):
    def unexpected_request(*args):
        pytest.fail("Platform called with missing references")

    monkeypatch.setattr(roomart, "generate", unexpected_request)
    with pytest.raises(ValueError, match=r"requires .*clubroom/0\.png"):
        roomart.generate_candidate(_job("clubroom/10"), tmp_path)


def test_generation_reuses_saved_candidates(tmp_path, monkeypatch):
    requests = []
    data = _png(Image.new("RGB", (1536, 1024), "#504d65"))

    def request(job, root):
        requests.append((job.key, root))
        return data

    monkeypatch.setattr(roomart, "generate", request)
    job = _job("clubroom/0")
    candidate = roomart.generate_candidate(job, tmp_path)
    assert (tmp_path / candidate).read_bytes() == data
    assert roomart.generate_candidate(job, tmp_path) == candidate
    assert requests == [(job.key, tmp_path)]


def test_review_produces_all_three_contact_sheets():
    images = {}
    for index, request in enumerate(request_manifest(room_jobs())["requests"]):
        job = _job(request["key"])
        if job.key.startswith("room-sheets/"):
            columns = 3 if len(request["outputs"]) > 4 else 2
            source = Image.new("RGBA", (1536, 1024))
            draw = ImageDraw.Draw(source)
            for cell in range(len(request["outputs"])):
                y, x = divmod(cell, columns)
                left, top = x * (1536 // columns) + 32, y * 512 + 32
                draw.rectangle((left, top, left + 100, top + 100), fill="#7c604b")
        else:
            source = Image.new("RGB", (1536, 1024), (index * 10, 64, 86))
        for path, data in export_room(job, _png(source)).items():
            with Image.open(BytesIO(data)) as runtime:
                images[path] = runtime.copy()

    sheets = _review_tiles(images)
    assert {name: sheet.size for name, sheet in sheets.items()} == {
        "clubroom": (1312, 618),
        "starter": (1312, 2266),
        "busy": (1312, 2266),
    }
    images[_job("clubroom/10").output] = images[_job("clubroom/0").output]
    with pytest.raises(ValueError, match="must be distinct"):
        _review_tiles(images)


def test_export_retry_preserves_existing_art(tmp_path):
    first, second = Path("first.png"), Path("second.png")
    _write_exports(tmp_path, {first: b"approved"})
    with pytest.raises(ValueError, match="different artwork"):
        _write_exports(tmp_path, {first: b"changed", second: b"new"})
    assert not (tmp_path / second).exists()
    _write_exports(tmp_path, {first: b"approved", second: b"new"})
    assert (tmp_path / first).read_bytes() == b"approved"
    assert (tmp_path / second).read_bytes() == b"new"
