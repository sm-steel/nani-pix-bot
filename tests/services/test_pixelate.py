import hashlib
import io

import pytest
from PIL import Image

from nani_pix_bot.models.enums import (
    DEFAULT_ALGORITHM,
    DISCOURAGED_ALGORITHMS,
    PixelAlgorithm,
)
from nani_pix_bot.services.pixelate import ALGORITHMS, pixelate, pixelate_image, render

_TEST_IMAGE_SIZE = 192
# Every algorithm must satisfy the shared mosaic properties below; which
# one is under test only matters for the identity and default cases.
_EVERY_ALGORITHM = list(PixelAlgorithm)


def _gradient_png(size: int = _TEST_IMAGE_SIZE) -> bytes:
    """A high-frequency image (every pixel a distinct color) so pixelation's
    blockiness is easy to detect — a smooth/solid image wouldn't show it."""
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    assert pixels is not None
    for x in range(size):
        for y in range(size):
            pixels[x, y] = (x % 256, y % 256, (x + y) % 256)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _unique_colors(png_bytes: bytes) -> int:
    with Image.open(io.BytesIO(png_bytes)) as image:
        return len(set(image.convert("RGB").get_flattened_data()))


def test_the_default_algorithm_is_median() -> None:
    """The /testpixels spike's verdict: NEAREST samples one arbitrary
    pixel per block and visibly speckles on real screenshots, where a
    rank-based mosaic keeps the block's dominant tone."""
    assert DEFAULT_ALGORITHM is PixelAlgorithm.MEDIAN


def test_every_algorithm_has_an_implementation() -> None:
    """The registry is what the starter's picker enumerates, so a member
    added to the enum without an implementation must fail here rather
    than at render time in a live game."""
    assert set(ALGORITHMS) == set(PixelAlgorithm)


def test_mode_is_the_only_discouraged_algorithm() -> None:
    """Marked worst in the picker: ModeFilter falls back to the centre
    pixel whenever no colour repeats in its window, which on a real
    (gradient-heavy, compression-softened) screenshot is most windows —
    so it speckles harder than the NEAREST it was meant to improve on."""
    assert PixelAlgorithm.MODE in DISCOURAGED_ALGORITHMS
    assert len(DISCOURAGED_ALGORITHMS) == 1


def _legacy_pixelate(image_bytes: bytes, target_width: int) -> bytes:
    """The pre-package implementation, verbatim, as a reference."""
    with Image.open(io.BytesIO(image_bytes)) as source:
        rgb = source.convert("RGB")
    width, height = rgb.size
    scale = target_width / width
    small_size = (target_width, max(1, round(height * scale)))
    small = rgb.resize(small_size, Image.Resampling.NEAREST)
    pixelated = small.resize((width, height), Image.Resampling.NEAREST)
    buffer = io.BytesIO()
    pixelated.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("target_width", [12, 64, 128])
def test_nearest_still_matches_the_pre_package_output(target_width: int) -> None:
    """NEAREST is what every existing game was rendered with, so the
    refactor must not shift it by even a byte."""
    original = _gradient_png()

    assert pixelate(original, target_width, PixelAlgorithm.NEAREST) == _legacy_pixelate(
        original, target_width
    )


@pytest.mark.parametrize("algorithm", _EVERY_ALGORITHM)
def test_pixelate_preserves_original_dimensions(algorithm: PixelAlgorithm) -> None:
    original = _gradient_png()

    result = pixelate(original, 12, algorithm)

    with Image.open(io.BytesIO(result)) as image:
        assert image.size == (_TEST_IMAGE_SIZE, _TEST_IMAGE_SIZE)


@pytest.mark.parametrize("algorithm", _EVERY_ALGORITHM)
@pytest.mark.parametrize("target_width", [12, 25, 64, 128, 512])
def test_pixelate_blocks_match_the_target_width(
    target_width: int, algorithm: PixelAlgorithm
) -> None:
    # Sized as an exact multiple of the target width so block boundaries
    # divide evenly, whatever width is passed in.
    block_size = 8
    original = _gradient_png(target_width * block_size)

    result = pixelate(original, target_width, algorithm)

    with Image.open(io.BytesIO(result)) as image:
        rgb = image.convert("RGB")
        pixels = rgb.load()
        assert pixels is not None
        top_left_block = {pixels[x, y] for x in range(block_size) for y in range(block_size)}
        assert len(top_left_block) == 1


@pytest.mark.parametrize("algorithm", _EVERY_ALGORITHM)
def test_pixelate_smaller_width_is_blockier(algorithm: PixelAlgorithm) -> None:
    original = _gradient_png()

    blockiest = pixelate(original, 12, algorithm)
    clearest = pixelate(original, 128, algorithm)

    assert _unique_colors(blockiest) < _unique_colors(clearest)


def _count_color_transitions_in_row(png_bytes: bytes, *, y: int) -> int:
    with Image.open(io.BytesIO(png_bytes)) as image:
        rgb = image.convert("RGB")
        pixels = rgb.load()
        assert pixels is not None
        width = rgb.size[0]
        previous = pixels[0, y]
        transitions = 0
        for x in range(1, width):
            current = pixels[x, y]
            if current != previous:
                transitions += 1
            previous = current
        return transitions


@pytest.mark.parametrize("algorithm", _EVERY_ALGORITHM)
def test_pixelate_is_resolution_independent(algorithm: PixelAlgorithm) -> None:
    """The whole point of downscaling to a fixed target width rather than
    a divisor of the source resolution: the same width should pixelate to
    the same number of blocks across the image regardless of the source
    image's resolution."""
    small = _gradient_png(192)
    large = _gradient_png(768)

    small_result = pixelate(small, 12, algorithm)
    large_result = pixelate(large, 12, algorithm)

    small_transitions = _count_color_transitions_in_row(small_result, y=0)
    large_transitions = _count_color_transitions_in_row(large_result, y=0)

    expected = 12 - 1
    assert small_transitions == expected
    assert large_transitions == expected


def _png(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_tile_box_covers_a_divisible_image() -> None:
    assert render.tile_box((80, 40), 0, (8, 8)) == (0, 0, 10, 5)
    assert render.tile_box((80, 40), 63, (8, 8)) == (70, 35, 80, 40)


def test_tile_boxes_exactly_tile_a_non_divisible_image() -> None:
    size = (83, 47)
    covered = sum(
        (right - left) * (bottom - top)
        for left, top, right, bottom in (render.tile_box(size, i, (8, 8)) for i in range(64))
    )
    assert covered == 83 * 47
    assert render.tile_box(size, 63, (8, 8))[2:] == (83, 47)


@pytest.mark.parametrize("index", [-1, 64])
def test_tile_box_rejects_out_of_range_index(index: int) -> None:
    with pytest.raises(ValueError, match="tile"):
        render.tile_box((80, 40), index, (8, 8))


def test_reveal_tiles_pastes_only_the_chosen_tiles() -> None:
    original = _png((255, 0, 0), (80, 40))
    pixelated = _png((0, 0, 255), (80, 40))

    result = Image.open(io.BytesIO(render.reveal_tiles(original, pixelated, [0, 63], (8, 8))))

    assert result.getpixel((1, 1)) == (255, 0, 0)
    assert result.getpixel((79, 39)) == (255, 0, 0)
    assert result.getpixel((40, 20)) == (0, 0, 255)


def test_reveal_tiles_resizes_a_differently_sized_pixelated_image() -> None:
    original = _png((255, 0, 0), (80, 40))
    pixelated = _png((0, 0, 255), (8, 4))

    result = Image.open(io.BytesIO(render.reveal_tiles(original, pixelated, [], (8, 8))))

    assert result.size == (80, 40)


def _sample_png() -> bytes:
    image = Image.new("RGB", (97, 61))
    for x in range(97):
        for y in range(61):
            image.putpixel((x, y), (x * 2 % 256, y * 4 % 256, (x * y) % 256))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("algorithm", list(PixelAlgorithm))
@pytest.mark.parametrize("width", [8, 20, 64])
def test_pixelate_image_matches_pixelate_bytes(algorithm: PixelAlgorithm, width: int) -> None:
    png = _sample_png()
    expected = Image.open(io.BytesIO(pixelate(png, width, algorithm))).convert("RGB")
    actual = pixelate_image(Image.open(io.BytesIO(png)).convert("RGB"), width, algorithm)
    assert actual.mode == "RGB"
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()


# sha256 of the RGB pixel bytes of `_sample_png()` pixelated to width 20, computed by running the
# ORIGINAL bytes-based `pixelate()` as of commit 4f5cb5b (before `pixelate_image` existed), not
# this branch's code - so a drift in the new image-based path can't hide behind itself.
_PRE_BRANCH_SHA256_AT_WIDTH_20 = {
    PixelAlgorithm.NEAREST: "27eec5a1d612fb13fac404c6f99703c8a1f1f4d1006e4723c91aafccb576c628",
    PixelAlgorithm.BOX: "604bef760c418084f2e56154c54a44c121f135410c9fd5fcb659e0366fa88fe5",
    PixelAlgorithm.MEDIAN: "37facded3f4d7e9865907223246abadaea30883e42cfbda9a5b4dd98e8475540",
    PixelAlgorithm.MODE: "743ff5ab6322f001d7a51f762f5487a2dfb5b6efda0f13a4b5231a16e9f63a1c",
    PixelAlgorithm.LANCZOS: "a5dca1365764844bdb07d02ac2106b1bcebe286f0a317b52ea7935579517b608",
}


def test_every_algorithm_has_a_pre_branch_hash() -> None:
    assert set(_PRE_BRANCH_SHA256_AT_WIDTH_20) == set(PixelAlgorithm)


@pytest.mark.parametrize("algorithm", list(PixelAlgorithm))
def test_pixelate_image_still_produces_the_pre_branch_pixels(algorithm: PixelAlgorithm) -> None:
    image = Image.open(io.BytesIO(_sample_png())).convert("RGB")
    actual = pixelate_image(image, 20, algorithm)
    digest = hashlib.sha256(actual.tobytes()).hexdigest()
    assert digest == _PRE_BRANCH_SHA256_AT_WIDTH_20[algorithm]


def test_six_tile_preview_and_reveal_have_same_boundaries():
    size = (601, 303)
    grid = (3, 2)
    assert render.tile_box(size, 5, grid) == (400, 151, 601, 303)
    dark = _png((30, 30, 30), size)
    preview = Image.open(io.BytesIO(render.tile_preview(dark, grid)))
    assert preview.size == size
    assert preview.getpixel((200, 30)) != (30, 30, 30)
    assert preview.getpixel((30, 151)) != (30, 30, 30)
    assert preview.getpixel((30, 30)) == (30, 30, 30)
    clear = _png((255, 0, 0), size)
    result = Image.open(io.BytesIO(render.reveal_tiles(clear, dark, [5], grid)))
    for point in [(400, 151), (600, 302)]:
        assert result.getpixel(point) == (255, 0, 0)
    for point in [(399, 151), (400, 150)]:
        assert result.getpixel(point) == (30, 30, 30)
