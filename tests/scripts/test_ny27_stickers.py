"""Verify the offline NY27 production and read-only inventory interfaces."""

import json
import logging
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw
from telegram import Bot

from scripts.ny27_stickers import art, generation, inventory
from scripts.ny27_stickers.__main__ import main
from scripts.ny27_stickers.manifest import (
    FILES,
    PACK,
    PETS,
    generation_jobs,
    load_manifest,
    references,
)


def _encoded(image: Image.Image, encoding: str = "WEBP", **options: object) -> bytes:
    output = BytesIO()
    image.save(output, encoding, **options)
    return output.getvalue()


def _shape(side: int = 512, variant: int = 0) -> Image.Image:
    image = Image.new("RGBA", (side, side))
    ImageDraw.Draw(image).rectangle((32, 48, 126 + variant, 214), fill=(24, 66, 94, 255))
    return image


def _batch(path: Path) -> None:
    (path / "stickers").mkdir()
    for variant, name in enumerate(FILES):
        (path / name).write_bytes(_encoded(_shape(variant=variant), lossless=True))


def test_tracker_order_and_canonical_references(tmp_path: Path):
    stickers = load_manifest()
    assert "".join(sticker["emoji"] for sticker in stickers) == (
        "🎉🎆🥱📺😴💥🍊🍜❄️🍀🌅🫂😱😏🙌🫠🔥🤭🥳📝😐💔😅🤦"
    )
    assert {sticker["pet"] for sticker in stickers if "pet" in sticker} == set(PETS)
    group = [path.as_posix() for path in references(stickers[1])]
    assert group == [
        "assets/mascot/main_reference.png",
        "assets/mascot/reference_sheet.png",
        "assets/mascot/club/hina/master.png",
        "assets/mascot/club/rei/master.png",
        "assets/mascot/club/souta/master.png",
        "assets/mascot/club/lineup.png",
        "assets/mascot/companions/hoshi/master.png",
    ]
    with pytest.raises(ValueError, match="canonical references are missing"):
        generation_jobs(stickers, tmp_path)
    for reference in {path for sticker in stickers for path in references(sticker)}:
        path = tmp_path / reference
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    jobs = generation_jobs(stickers, tmp_path)
    assert jobs["model"] == "gpt-image-2.6-sunburst"
    assert "Nani Pix leans toward the viewer" in json.dumps(jobs)


def test_cutout_export_adds_white_stroke_and_translucent_shadow(tmp_path: Path):
    source = tmp_path / "01.png"
    _shape().save(source)
    finished = art.check_sticker(art.finish_cutout(source), "01.webp")
    assert finished.height == 512
    assert finished.width < 512
    assert (255, 255, 255, 255) in set(finished.get_flattened_data())
    assert any(
        isinstance(pixel, tuple) and pixel[:3] == (0, 0, 0) and 0 < pixel[3] < 255
        for pixel in finished.get_flattened_data()
    )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"x" * (art.MAX_BYTES + 1), "exceeds"),
        (_encoded(_shape(400)), "longest side"),
        (_encoded(Image.new("RGB", (512, 512), "red")), "transparent pixels"),
        (_encoded(_shape(), "PNG"), "readable webp"),
        (_encoded(_shape(), save_all=True, append_images=[_shape(variant=5)]), "static image"),
    ],
    ids=["oversized", "dimensions", "opaque", "png", "animated"],
)
def test_validation_rejects_noncompliant_stickers(data: bytes, message: str):
    with pytest.raises(ValueError, match=message):
        art.check_sticker(data, "01.webp")


def test_validation_detects_incomplete_and_duplicate_batches(tmp_path: Path):
    _batch(tmp_path)
    files = art.read_batch(tmp_path)
    files[FILES[-1]] = files[FILES[0]]
    with pytest.raises(ValueError, match=r"24\.webp duplicates stickers/01\.webp"):
        art.validate_batch(files)
    del files[FILES[-1]]
    with pytest.raises(ValueError, match="exactly"):
        art.validate_batch(files)


def test_delivery_cli_produces_the_reviewed_sheet_and_zip(tmp_path: Path):
    _batch(tmp_path)
    sheet = tmp_path / "review.png"
    package = tmp_path / "owner.zip"
    assert main(["validate", str(tmp_path)]) == 0
    assert main(["sheet", str(tmp_path), str(sheet)]) == 0
    assert main(["package", str(tmp_path), str(package)]) == 0
    with Image.open(sheet) as preview:
        assert preview.getpixel((9, 26)) == (244, 246, 249)
        assert preview.getpixel((115, 26)) == (34, 46, 61)
    with ZipFile(package) as archive:
        assert archive.namelist() == [
            "manifest.json",
            "owner-checklist.md",
            "contact-sheet.png",
            *FILES,
        ]
        assert archive.read("contact-sheet.png") == sheet.read_bytes()
        assert archive.read(FILES[-1]) == (tmp_path / FILES[-1]).read_bytes()


def test_inventory_flags_capacity_and_compares_pixels():
    planned = load_manifest()
    image = _shape()
    existing = [inventory.ExistingSticker(1, "same", "❄", "static", art.pixel_digest(image))]
    existing.extend(
        inventory.ExistingSticker(position, str(position), "", "animated", None)
        for position in range(2, 98)
    )
    report, ready = inventory.inventory_report(existing, planned, {FILES[0]: image})
    assert report["available"] == 23
    assert report["fits"] is False
    assert report["emoji_overlaps"] == {FILES[8]: [1]}
    assert report["exact_pixel_duplicates"] == {FILES[0]: [1]}
    assert not ready
    _, duplicate_ready = inventory.inventory_report(existing[:96], planned, {FILES[0]: image})
    assert not duplicate_ready
    _, capacity_ready = inventory.inventory_report(existing[:96], planned, {})
    assert capacity_ready


def _pack_log_levels() -> tuple[int, ...]:
    return tuple(logging.getLogger(name).level for name in ("httpx", "httpcore", "telegram"))


async def test_pack_fetch_uses_only_read_methods(monkeypatch: pytest.MonkeyPatch):
    previous_levels = _pack_log_levels()
    static = SimpleNamespace(
        is_animated=False, is_video=False, file_id="download", file_unique_id="static", emoji="🥱"
    )
    video = SimpleNamespace(
        is_animated=False, is_video=True, file_id="unused", file_unique_id="video", emoji=None
    )
    pack = SimpleNamespace(name=PACK, sticker_type="regular", stickers=[static, video])
    bot = Mock(spec=Bot)
    bot.get_sticker_set.return_value = pack
    bot.get_file.return_value.download_as_bytearray = AsyncMock(
        return_value=bytearray(_encoded(_shape(), lossless=True))
    )
    monkeypatch.setattr(inventory, "Bot", Mock(return_value=bot))
    previews: dict[int, Image.Image] = {}
    entries = await inventory.fetch_pack("unused", None, previews)
    assert _pack_log_levels() == previous_levels
    assert [entry.format for entry in entries] == ["static", "video"]
    assert entries[0].pixels == art.pixel_digest(_shape())
    assert entries[1].pixels is None
    assert [call[0] for call in bot.method_calls] == ["get_sticker_set", "get_file"]
    assert list(previews) == [1]
    bot.get_sticker_set.assert_awaited_once_with("nani_pix_by_nani_pix_bot")
    bot.get_file.assert_awaited_once_with("download")


async def test_pack_fetch_restores_log_levels_on_failure(monkeypatch: pytest.MonkeyPatch):
    previous_levels = _pack_log_levels()

    def unavailable(**_kwargs: object) -> None:
        assert _pack_log_levels() == (logging.CRITICAL,) * 3
        raise OSError("connection failed")

    monkeypatch.setattr(inventory, "HTTPXRequest", unavailable)
    with pytest.raises(ValueError, match="read-only telegram lookup was unsuccessful"):
        await inventory.fetch_pack("unused", None, {})
    assert _pack_log_levels() == previous_levels


def test_generation_uses_both_nani_references_and_keeps_existing_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    png = _encoded(_shape(), "PNG")
    platform = SimpleNamespace(
        ImageJob=SimpleNamespace, MODEL="gpt-image-2.6-sunburst", generate=Mock(return_value=png)
    )
    importer = Mock(return_value=platform)
    monkeypatch.setattr(generation, "import_module", importer)
    generation.generate_candidates(tmp_path, [1])
    importer.assert_called_once_with("scripts.ny27_art.platform")
    job, _ = platform.generate.call_args.args
    assert tuple(path.name for path in job.references) == (
        "main_reference.png",
        "reference_sheet.png",
    )
    assert (tmp_path / "01.png").read_bytes() == png
    with pytest.raises(ValueError, match="candidate files already exist"):
        generation.generate_candidates(tmp_path, [1])


def test_partial_review_preserves_numbering_and_full_package_gate(tmp_path: Path):
    source = tmp_path / "cutouts"
    source.mkdir()
    _shape().save(source / "13.png")
    batch = tmp_path / "batch"
    sheet = tmp_path / "contact.png"
    assert main(["export", str(source), str(batch), "--numbers", "13"]) == 0
    assert main(["sheet", str(batch), str(sheet), "--partial"]) == 0
    assert sheet.is_file()
    assert set(art.read_batch(batch)) == {FILES[12]}
    assert main(["package", str(batch), str(tmp_path / "owner.zip")]) == 1
