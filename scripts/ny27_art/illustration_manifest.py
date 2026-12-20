"""Production requests for New Year key art, album, episodes and friendship images."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .illustration_briefs import ALBUM, CLUB_CAST, FRIENDSHIP, PETS, STORY, H, N, R, S
from .manifest import CLUB, MASCOT, NANI, ImageJob

RUN_ASSETS = Path("src/nani_pix_bot/assets/seasons/newyear_1")
LANDSCAPE = (1536, 864)
GRADE_CLEAR = (0.25, 0.20, 0.75, 0.80)
_STYLE = (
    "Original cel-shaded anime art for a winter club marathon. Use clean silhouettes, natural "
    "hands, and faithful local colors from the supplied masters. No lettering, numbers, logos, "
    "signatures or UI. Preserve expressions and props at phone size."
)
_GRAPHIC_STYLE = (
    "Isolated graphic asset with true alpha. No people, faces, portraits, figures, lettering, "
    "numbers, logos, mockup or display surface."
)
_WIDE = (
    "Paint the whole canvas as an opaque scene. Compose for a centered 16:9 crop. "
    "Keep faces, fingers and essential props inside the central 80 percent of the canvas."
)
_BANNER = (
    "Keep the top-center ribbon area, left-center stamp and title area, and bottom-center date "
    "area quiet for EN/RU overlays. Keep faces above the midline on the right."
)
_CUTOUT = "Keep the whole design at least 10 percent from every edge on true transparent alpha."
_ALBUM_LIGHT = (
    "Early evening, golden ceiling lights and indigo window reflections.",
    "Late evening, intimate amber table light against blue window glass.",
    "After hours, quiet indigo with a single cool CRT glow.",
    "Midnight CRT color spill edged with amber and indigo.",
    "Blue hour, frosty indigo edged with lantern amber.",
    "Peach dawn, pale gold highlights and long indigo shadows.",
)


class _Layout(Enum):
    SCENE = (None, False)
    STAMP = (512, True)
    FORTUNE = (768, True)
    GRADE = (None, True)


@dataclass(frozen=True)
class Illustration:
    """A shared image request paired with its runtime export instructions."""

    job: ImageJob
    group: str
    dimensions: tuple[int, int]
    alpha: bool = False

    @property
    def signature(self) -> str | None:
        """Return the author of the separately drawn friendship signature."""
        if self.group == "friendship" and self.job.output.stem == "signed":
            return self.job.output.parent.name
        return None

    @property
    def framed_output(self) -> Path | None:
        """Return the portrait's secondary room export path when applicable."""
        if self.group == "friendship" and self.job.output.stem == "portrait":
            return self.job.output.with_name("framed.webp")
        return None


def _references(cast: tuple[str, ...], pets: tuple[str, ...]) -> tuple[Path, ...]:
    nani = NANI if N in cast else ()
    friends = tuple(CLUB / name / "master.png" for name in cast if name != N)
    lineup = (CLUB / "lineup.png",) if len(cast) > 1 else ()
    companions = tuple(MASCOT / "companions" / name / "master.png" for name in pets)
    return (*nani, *friends, *lineup, *companions)


def _request(
    file: str,
    group: str,
    prompt: str,
    roster: tuple[str, ...] = (),
    layout: _Layout = _Layout.SCENE,
) -> Illustration:
    path = Path(file)
    cast = tuple(name for name in roster if name not in PETS)
    pets = tuple(name for name in roster if name in PETS)
    cast_names = ", ".join(FRIENDSHIP[name][0] for name in cast)
    subjects = f"Show exactly these club members: {cast_names}." if cast else "No people."
    animals = f"Show exactly these companions: {', '.join(pets)}." if pets else "No companions."
    square, alpha = layout.value
    composition = _CUTOUT if square else _WIDE if layout is _Layout.SCENE else ""
    style = _GRAPHIC_STYLE if alpha and not roster else _STYLE
    job = ImageJob(
        key=f"illustrations/{path.with_suffix('').as_posix()}",
        output=RUN_ASSETS / path,
        prompt=" ".join(part for part in (style, subjects, animals, composition, prompt) if part),
        size="1024x1024" if square else "1536x1024",
        references=_references(cast, pets),
        runtime_size=square,
    )
    return Illustration(job, group, (square, square) if square else LANDSCAPE, alpha)


def _season() -> tuple[Illustration, ...]:
    return (
        _request(
            "key_visual.jpg",
            "season",
            f"{_BANNER} Opening gathering around the kotatsu, warm amber and bright winter coats. "
            "Hina greets late arrivals as Nani raises the remote.",
            CLUB_CAST,
        ),
        _request(
            "teaser.jpg",
            "season",
            f"{_BANNER} An empty indigo clubroom immediately before arrival. Focus on the amber "
            "projector beam on an empty wall, drifting dust and a waiting bowl of mandarins.",
        ),
        _request(
            "finale.jpg",
            "season",
            f"{_BANNER} Wide rooftop at peach dawn. Nani and the friends huddle beneath blankets "
            "near the repaired projector. Leave open sky and soft snow for the banner overlay.",
            CLUB_CAST,
        ),
        _request(
            "stamp.png",
            "season",
            "Round indigo enamel club seal, single amber film reel with a small star-clip pin. "
            "Use bold shapes readable at 64 pixels and a restrained pewter rim. "
            "Leave 15 percent of the canvas transparent on all edges. No outer glow or shadow.",
            layout=_Layout.STAMP,
        ),
        _request(
            "stamp_plus.png",
            "season",
            "Round premium seal using the same single film reel and star-clip pin silhouette. "
            "Use a thick faceted gold rim and peach enamel readable at 64 pixels. "
            "Leave 15 percent of the canvas transparent on all edges. No outer glow or shadow.",
            layout=_Layout.STAMP,
        ),
        *_glitches(),
        *_fortunes(),
        *_grade(),
    )


def _glitches() -> tuple[Illustration, ...]:
    shots = (
        (
            "microsleep",
            (R,),
            "Inside the amber winter clubroom, Rei jolts awake over folded arms at the kotatsu. "
            "A compact CRT is visible beside her, with eyelid bands fading at the corners.",
        ),
        (
            "broken_projector",
            (S,),
            "Inside the amber winter clubroom, Souta catches the loose cable of a visible "
            "projector. The crooked picture washes over the wall behind him.",
        ),
        (
            "dream_sequence",
            (N,),
            "Nani gasps inside a pastel chromatic dream as her wand sheds pixels.",
        ),
        (
            "wrong_channel",
            (H,),
            "Hina taps a remote in surprise as an unrelated projection slides away.",
        ),
    )
    return tuple(
        _request(f"glitches/{key}.webp", "season", prompt, cast) for key, cast, prompt in shots
    )


def _fortunes() -> tuple[Illustration, ...]:
    shots = (
        ("daikichi", (), "A compact landscape emblem of snow-capped Fuji under two amber clouds."),
        ("kichi", (), "A russet hawk banking over indigo winter ridges with outstretched wings."),
        ("shokichi", (), "A still life of three purple eggplants, paper stars and evergreen."),
        ("kyo", (N,), "Nani snoozes on a cushion with her hat tipped and wand cradled safely."),
    )
    return tuple(
        _request(
            f"omikuji/{key}.png",
            "season",
            f"One self-contained die-cut fortune illustration. {prompt}",
            cast,
            layout=_Layout.FORTUNE,
        )
        for key, cast, prompt in shots
    )


def _grade() -> tuple[Illustration, ...]:
    border = (
        "Abstract transparent 16:9 post-processing texture. No landscape, architecture, sky, "
        "props, solid border, frame or pictorial elements. Keep the middle half of the width "
        "and middle 60 percent of the height fully transparent where they intersect."
    )
    return (
        _request(
            "grade/warm_edges.png",
            "season",
            f"{border} Only two soft amber blooms at the upper corners and a faint indigo rim.",
            layout=_Layout.GRADE,
        ),
        _request(
            "grade/snow.png",
            "season",
            f"{border} Only twelve isolated tiny soft white flakes scattered at the upper corners.",
            layout=_Layout.GRADE,
        ),
    )


def _foreground(cast: tuple[str, ...], number: int) -> str:
    start = (number - 1) % len(CLUB_CAST)
    order = CLUB_CAST[start:] + CLUB_CAST[:start]
    return FRIENDSHIP[next(member for member in order if member in cast)][0]


def _album() -> tuple[Illustration, ...]:
    jobs = []
    for index, (group, shots) in enumerate(ALBUM):
        for slot, (cast, shot) in enumerate(shots, 1):
            number = 6 * index + slot
            clip = (
                "Repeat Hina's gold star clip as a small visual motif, on Hina or as a star prop. "
                "Leave some negative space and keep the figures inside a centered 4:3 crop."
            )
            spoiler = (
                "Treat this as a self-contained moment without story revelations."
                if slot > 3
                else "Treat this as an ending card for the corresponding episode."
            )
            prompt = (
                f"{_ALBUM_LIGHT[index]} {shot} "
                f"Place {_foreground(cast, number)} in the foreground. {clip} {spoiler}"
            )
            jobs.append(_request(f"album/{number:02}.webp", f"album/{group}", prompt, cast))
    return tuple(jobs)


def _story() -> tuple[Illustration, ...]:
    return tuple(
        _request(
            f"story/{number:02}.webp",
            "story",
            f"{_ALBUM_LIGHT[min(number - 1, 5)]} {shot} Keep the bottom edge quiet for captions.",
            (*cast, *PETS) if number >= 8 else cast,
        )
        for number, (cast, shot) in enumerate(STORY, 1)
    )


def _friendship() -> tuple[Illustration, ...]:
    layouts = {
        "vignette": "Stage a quiet platonic vignette with a clear gesture.",
        "signed": "Keep the lower right unbroken and dark for a separately applied signature.",
        "portrait": "Center the subject in a warm portrait with space for a room frame.",
    }
    return tuple(
        _request(
            f"friends/{character}/{kind}.webp",
            "friendship",
            f"Use soft amber winter clubroom light. {shot} {layouts[kind]}",
            (character,),
        )
        for character, (_, *shots) in FRIENDSHIP.items()
        for kind, shot in zip(layouts, shots, strict=True)
    )


def illustration_jobs() -> tuple[Illustration, ...]:
    """List 70 illustrations and two grade overlays in production order."""
    return (*_season(), *_album(), *_story(), *_friendship())
