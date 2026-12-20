"""Render the user's guide's example achievement cards.

Builds a gold unlock card and a yearly champions card the way
`jobs/announcements.py` and `services/achievements/podium.py` do, from the
bot's own strings, default rewards and card backgrounds, then draws them with
the bot's own renderer, once per language. The players are made up and have
no avatar, so the cards show the initials faces the bot falls back to.
Called by `docs/site`'s predev/prebuild npm scripts; the output directory is
gitignored.

It also draws each run's cards with the production
renderers and its committed art: the season-start post, a profile card over
each of its banners, and a profile card showing the stamps. Those are
WebP: the renders are photographs and would weigh about a megabyte each as PNG.

For a run page's cosmetics section it draws each stage frame and costume on the key visual
(a stage-3 image), and renders each win effect and reveal transition as the
same MP4 clip `/cosmetics` previews it with, on the key visual. The clips need ffmpeg
(pinned in mise.toml) and go to the site's public/ folder, also gitignored.

Usage: uv run python scripts/gen_docs_cards.py
"""

import argparse
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from nani_pix_bot.models.enums import (
    DEFAULT_ALGORITHM,
    CosmeticSlot,
    OutboxKind,
    Rarity,
)
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.definition import SeasonRun
from nani_pix_bot.seasons.mechanics import DEFAULT_PALETTE
from nani_pix_bot.services import i18n, mascot
from nani_pix_bot.services.achievements import catalogue, names
from nani_pix_bot.services.achievements.definitions import threshold
from nani_pix_bot.services.achievements.rewards import POINTS
from nani_pix_bot.services.cards import (
    CARD_SIZE,
    BadgeEntry,
    PodiumCard,
    PodiumEntry,
    ProfileCard,
    SeasonBanner,
    StampEntry,
    UnlockCard,
    load_background,
    podium_slot,
    render_podium_card,
    render_profile_card,
    render_season_banner,
    render_unlock_card,
    season_background,
    season_stamp,
    unlock_slot,
)
from nani_pix_bot.services.cards.backgrounds import SEASON_ART_DIR
from nani_pix_bot.services.cosmetics import looks, previews, profile, stage
from nani_pix_bot.services.economy.config import DEFAULT_AMOUNTS, EconomyKey
from nani_pix_bot.services.reveal import pipeline

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "site" / "src" / "assets" / "generated"
CLIPS_DIR = ROOT / "docs" / "site" / "public" / "generated"
LANGS = ("en", "ru")

ACHIEVEMENT = "sharpshooter"
PLAYER = "@hana"
# @hana's made-up player id. The bot seeds the avatar colour and the
# background pick with it; the podium players are ids 1, 2, 3 in order.
UNLOCK_SEED = 1
YEAR = "2025"
# (name, 🌟 score, wins), in podium order.
PODIUM = (("@hana", 64, 21), ("@kenji", 51, 17), ("@mio", 38, 12))


def unlock_card(lang: str) -> UnlockCard:
    defn = catalogue.get(ACHIEVEMENT)
    tier = defn.rarities.index(Rarity.GOLD) + 1
    return UnlockCard(
        headline=i18n.t("card.unlocked", lang),
        name=names.title(defn, tier, "", lang),
        description=i18n.t(f"achievement.{ACHIEVEMENT}.desc", lang, n=threshold(defn, tier)),
        handle=PLAYER,
        reward=DEFAULT_AMOUNTS[EconomyKey.ACHIEVEMENT_GOLD],
        points_label=i18n.t("card.points", lang, points=POINTS[Rarity.GOLD]),
        rarity_label=i18n.t("achievement.rarity.gold", lang),
        rarity=Rarity.GOLD,
        seed=UNLOCK_SEED,
    )


def podium_card(lang: str) -> PodiumCard:
    entries = tuple(
        PodiumEntry(
            name,
            i18n.t("card.score", lang, score=score, wins=wins),
            seed=place,  # the player id: places 1, 2, 3 are ids 1, 2, 3
            rank=place,
        )
        for place, (name, score, wins) in enumerate(PODIUM, start=1)
    )
    title = i18n.t("card.podium.year", lang, period=names.period_label(YEAR, lang))
    return PodiumCard(title, entries)


@dataclass(frozen=True)
class DocsRun:
    """One season run the guide draws: its registry id, the file-name slug, and the
    made-up profile card and start-post values."""

    run_id: str
    slug: str
    title_key: str
    run_badge: tuple[str, Rarity] | None
    # The made-up season dates the start card shows, written the way the bot writes them.
    dates: str
    illustrations: Path | None = None


NEWYEAR = DocsRun(
    "newyear_1",
    "newyear",
    "title.one_more_episode",
    None,
    "21.12 12:00 \u2013 11.01 00:00 (Europe/Moscow)",
)
GLITCHES = ("microsleep", "broken_projector", "dream_sequence", "wrong_channel")


DOCS_RUNS = (
    DocsRun(
        "sakura_1",
        "sakura",
        "title.hanami_host",
        ("hanami_party", Rarity.BRONZE),
        "12.10 18:00 \u2013 22.10 18:00 (Europe/Moscow)",
    ),
    DocsRun(
        "yokai_1",
        "yokai",
        "title.onmyoji",
        ("gashadokuro", Rarity.SILVER),
        "29.10 06:00 \u2013 13.11 06:00 (Europe/Moscow)",
    ),
    NEWYEAR,
)
# Sakura's file names predate the slug scheme and stay as they are (the published pages
# link them): its stamps card is `profile-stamps-*`, the others' `profile-<slug>-stamps-*`.
LEGACY_SLUG = "sakura"
WEBP_QUALITY = 85
# The profile cards: a made-up player with the run's title, two achievements (a run one
# and a gold Sharpshooter), 2 seasons played and 12 cosmetics owned.
PROFILE_SEASONS, PROFILE_COSMETICS = 2, 12
# The frame stills show the key visual at stage 3, at the default width.
FRAME_STAGE_WIDTH = previews.FRAME_STAGE_WIDTH


def webp(png: bytes, *, max_size: tuple[int, int] | None = None) -> bytes:
    """Re-encode a render as WebP, optionally shrinking oversized illustrations."""
    out = BytesIO()
    with Image.open(BytesIO(png)) as image:
        if max_size is not None:
            image.thumbnail(max_size, Image.Resampling.LANCZOS)
        image.save(out, "WEBP", quality=WEBP_QUALITY)
    return out.getvalue()


def run(docs: DocsRun) -> SeasonRun:
    found = registry.get(docs.run_id)
    if found is None:
        raise LookupError(f"{docs.run_id} is not in the season registry")
    return found


def season_banner(docs: DocsRun, lang: str) -> SeasonBanner:
    season = run(docs)
    return SeasonBanner(
        headline=i18n.t(f"card.season.{OutboxKind.SEASON_START.value}", lang),
        title=season.name(lang.upper()),
        subtitle=docs.dates,
        stamp=_stamp_art(docs, plus=False),
        palette=season.palette if docs.run_id == NEWYEAR.run_id else DEFAULT_PALETTE,
    )


def plain_season_banner(docs: DocsRun, lang: str) -> SeasonBanner:
    """The season's card with no ribbon and no dates: the run page's own picture."""
    return replace(season_banner(docs, lang), headline="", subtitle="")


def banner_files(docs: DocsRun) -> tuple[str, ...]:
    """The run's profile-banner file names, in the order the run lists them."""
    return tuple(i.look for i in run(docs).items if i.slot is CosmeticSlot.PROFILE_BANNER)


def _profile(docs: DocsRun, lang: str, stamps: tuple[StampEntry, ...]) -> ProfileCard:
    season = run(docs)
    title = next(i for i in season.items if i.key == docs.title_key)
    sharpshooter = catalogue.get(ACHIEVEMENT)
    tier = sharpshooter.rarities.index(Rarity.GOLD) + 1
    badges = (BadgeEntry(names.title(sharpshooter, tier, "", lang), Rarity.GOLD),)
    if docs.run_badge is not None:
        key, rarity = docs.run_badge
        badge = next(a for a in season.achievements if a.key == key)
        badges += (BadgeEntry(badge.name(lang.upper()), rarity),)
    return ProfileCard(
        name=PLAYER,
        title=title.name(lang.upper()),
        stamps=stamps,
        stats=profile.stats(PROFILE_SEASONS, PROFILE_COSMETICS, lang),
        seed=UNLOCK_SEED,
        badges=badges,
    )


def _stamp_art(docs: DocsRun, *, plus: bool) -> bytes | None:
    if docs.illustrations is None:
        return season_stamp(docs.run_id, plus=plus)
    name = "stamp_plus.png" if plus else "stamp.png"
    return (docs.illustrations / name).read_bytes()


def _stamp(docs: DocsRun, lang: str, *, gold: bool, plus: bool) -> StampEntry:
    return StampEntry(run(docs).name(lang.upper()), gold=gold, art=_stamp_art(docs, plus=plus))


def banner_card(docs: DocsRun, lang: str) -> ProfileCard:
    """The profile card over one of the run's banners, with the season's plain stamp."""
    return _profile(docs, lang, (_stamp(docs, lang, gold=False, plus=False),))


def stamps_card(docs: DocsRun, lang: str) -> ProfileCard:
    """The profile card with the three stamps a player can hold: scored only,
    pass completed (gold ring), and the plus one (gold ring and gold art)."""
    return _profile(
        docs,
        lang,
        (
            _stamp(docs, lang, gold=False, plus=False),
            _stamp(docs, lang, gold=True, plus=False),
            _stamp(docs, lang, gold=True, plus=True),
        ),
    )


def banner_stem(file_name: str) -> str:
    return file_name.rsplit(".", 1)[0].replace("_", "-")


def stamps_file(docs: DocsRun, lang: str) -> str:
    middle = "" if docs.slug == LEGACY_SLUG else f"{docs.slug}-"
    return f"profile-{middle}stamps-{lang}.webp"


def season_images(docs: DocsRun, lang: str) -> dict[str, bytes]:
    """The run's images of one language, by file name. The stamps card sits on the
    key visual, which is what a card with no equipped banner shows."""
    key_visual = _key_visual(docs)
    files = {
        f"season-{docs.slug}-{lang}.webp": webp(
            render_season_banner(season_banner(docs, lang), key_visual)
        ),
        f"season-{docs.slug}-plain-{lang}.webp": webp(
            render_season_banner(plain_season_banner(docs, lang), key_visual)
        ),
        stamps_file(docs, lang): webp(
            render_profile_card(stamps_card(docs, lang), None, key_visual)
        ),
    }
    for file_name in banner_files(docs):
        banner = looks.banner_path(docs.run_id, file_name).read_bytes()
        files[f"profile-{banner_stem(file_name)}-{lang}.webp"] = webp(
            render_profile_card(banner_card(docs, lang), None, banner)
        )
    return files


def _key_visual(docs: DocsRun) -> bytes:
    if docs.illustrations is not None:
        return (docs.illustrations / "key_visual.jpg").read_bytes()
    found = season_background(docs.run_id)
    if found is None:
        raise LookupError(f"{docs.run_id} has no key visual")
    return found


def glitch_stills(docs: DocsRun) -> dict[str, bytes]:
    """The Sleepy Glitch illustrations, shared by both guide languages."""
    if docs.run_id != NEWYEAR.run_id:
        return {}
    folder = (docs.illustrations or SEASON_ART_DIR / docs.run_id) / "glitches"
    return {
        f"glitch-{key.replace('_', '-')}.webp": webp(
            (folder / f"{key}.webp").read_bytes(), max_size=CARD_SIZE
        )
        for key in GLITCHES
    }


def _resolved(docs: DocsRun, slot: CosmeticSlot) -> tuple[registry.ResolvedItem, ...]:
    """The run's items of `slot`, in the order the run lists them, as the bot resolves them."""
    items = registry.all_items()
    return tuple(items[f"{docs.run_id}/{i.key}"] for i in run(docs).items if i.slot is slot)


def cosmetic_stem(resolved: registry.ResolvedItem) -> str:
    """`host_frame.gold_washi` -> `gold-washi`."""
    return resolved.item.key.split(".", 1)[1].replace("_", "-")


def _stage_3(docs: DocsRun, frame: str | None) -> bytes:
    """The key visual as a real game posts stage 3: pixelated, painted in the season's
    style, then `frame` (None for no frame)."""
    return stage.stage_png_with(
        _key_visual(docs),
        FRAME_STAGE_WIDTH,
        DEFAULT_ALGORITHM,
        frame,
        stage.SeasonLook(run(docs).style),
    )


def frame_stills(docs: DocsRun) -> dict[str, bytes]:
    """Each of the run's frames on the key visual as a real game posts stage 3, then Nani
    in stage 3's pose. No text: one set."""
    pose = mascot.stage_pose(3, 5)
    return {
        f"frame-{cosmetic_stem(resolved)}.webp": webp(
            mascot.add_to_png(_stage_3(docs, resolved.item.look), pose)
        )
        for resolved in _resolved(docs, CosmeticSlot.HOST_FRAME)
    }


def costume_looks(docs: DocsRun) -> dict[str, str]:
    """Map filenames to costume looks, including New Year's default and album finale."""
    costumes = {
        cosmetic_stem(item): item.item.look for item in _resolved(docs, CosmeticSlot.MASCOT_COSTUME)
    }
    if docs.run_id == NEWYEAR.run_id:
        default = run(docs).mascot_costume
        if default is None:
            raise LookupError("newyear_1 has no default costume")
        costumes.setdefault(default.replace("_", "-"), default)
        costumes.setdefault("first-sunrise", "first_sunrise")
    return costumes


def costume_stills(docs: DocsRun) -> dict[str, bytes]:
    """Nani in each of the run's costumes on the unframed stage-3 key visual. No text:
    one set. A run with no costumes writes none."""
    pose = mascot.stage_pose(3, 5)
    costumes = costume_looks(docs)
    if not costumes:
        return {}
    base = _stage_3(docs, None)
    return {
        f"costume-{stem}.webp": _costume_still(base, pose, look) for stem, look in costumes.items()
    }


def _costume_still(base: bytes, pose: mascot.Pose, costume: str) -> bytes:
    with Image.open(mascot.pose_path(pose, costume)) as source:
        source.verify()
    return webp(mascot.add_to_png(base, pose, costume))


def _sample_viewer(lang: str) -> previews.Viewer:
    """The guide has no viewer: its badges read the localized "@you"."""
    you = i18n.t("cosmetics.preview.you", lang)
    return previews.Viewer(player_id=0, handle=you, full_name=you)


def clip_jobs(docs: DocsRun) -> dict[str, previews.ClipJob]:
    """The /cosmetics preview clip of each of the run's win effects (per language: its badge
    reads the localized "you") and reveal transitions (one, no text), by file name."""
    jobs: dict[str, previews.ClipJob] = {}
    for resolved in _resolved(docs, CosmeticSlot.WIN_EFFECT):
        for lang in LANGS:
            job = previews.clip_job(resolved, _sample_viewer(lang))
            if job is not None:
                jobs[f"win-{cosmetic_stem(resolved)}-{lang}.mp4"] = job
    for resolved in _resolved(docs, CosmeticSlot.HOST_TRANSITION):
        job = previews.clip_job(resolved, _sample_viewer(LANGS[0]))
        if job is not None:
            jobs[f"transition-{cosmetic_stem(resolved)}.mp4"] = job
    return jobs


def clip_image(docs: DocsRun) -> bytes:
    """The key visual cropped to the previews' size, so the clips look like a game of the
    run and stay as small as the bot's own previews."""
    out = BytesIO()
    with Image.open(BytesIO(_key_visual(docs))) as image:
        ImageOps.fit(image.convert("RGB"), previews.SAMPLE_SIZE).save(out, format="PNG")
    return out.getvalue()


def _available_runs() -> tuple[DocsRun, ...]:
    """Skip a draft whose illustrations have yet to reach the packaged assets."""
    return tuple(
        docs
        for docs in DOCS_RUNS
        if not run(docs).draft or (SEASON_ART_DIR / docs.run_id / "key_visual.jpg").is_file()
    )


def generate_clips(out_dir: Path, runs: tuple[DocsRun, ...] | None = None) -> None:
    """The win-effect and transition clips of every run, rendered by the preview pipeline
    on its key visual. MP4s are served as-is, so they go to the site's public/ folder."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for docs in _available_runs() if runs is None else runs:
        image = clip_image(docs)
        for file_name, job in clip_jobs(docs).items():
            clip = pipeline.preview_clip(
                image, DEFAULT_ALGORITHM, previews.STAGE_WIDTHS, job.effect, job.ending()
            )
            (out_dir / file_name).write_bytes(clip)


def generate(out_dir: Path, runs: tuple[DocsRun, ...] | None = None) -> None:
    if runs is None:
        runs = _available_runs()
    out_dir.mkdir(parents=True, exist_ok=True)
    for docs in runs:
        stills = {**frame_stills(docs), **costume_stills(docs), **glitch_stills(docs)}
        for file_name, data in stills.items():
            (out_dir / file_name).write_bytes(data)
    for lang in LANGS:
        background = load_background(unlock_slot(Rarity.GOLD), UNLOCK_SEED)
        unlock = render_unlock_card(unlock_card(lang), None, background)
        (out_dir / f"unlock-{lang}.png").write_bytes(unlock)
        podium = podium_card(lang)
        background = load_background(podium_slot("year"), podium.entries[0].seed)
        (out_dir / f"podium-{lang}.png").write_bytes(render_podium_card(podium, background))
        for docs in runs:
            for file_name, data in season_images(docs, lang).items():
                (out_dir / file_name).write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--newyear-art", type=Path, help="Render New Year from this illustration folder."
    )
    parser.add_argument("--costumes", type=Path, help="Read costume poses from this asset folder.")
    args = parser.parse_args()
    if args.costumes is not None:
        mascot.COSTUME_DIR = args.costumes
    selected = (replace(NEWYEAR, illustrations=args.newyear_art),) if args.newyear_art else None
    generate(OUT_DIR, selected)
    generate_clips(CLIPS_DIR, selected)
