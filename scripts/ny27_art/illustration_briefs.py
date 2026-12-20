"""Shot lists for the season, album and story illustration manifests."""

N = "nani"
H = "hina"
R = "rei"
S = "souta"
CLUB_CAST = (N, H, R, S)
PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")

# Cast is in visual priority order. Album indices follow the runtime catalogue.
ALBUM = (
    (
        "clubroom",
        (
            (CLUB_CAST, "Doorway wide shot. Nani welcomes the arriving club into warm lamplight."),
            ((H, R), "Floor-level shot. Hina and Rei reach for the same cushion by the outlet."),
            (CLUB_CAST, "Overhead watchlist debate. Spread blank film sleeves around the kotatsu."),
            ((S, N), "Low side view of Souta plugging in the projector while Nani holds a light."),
            ((R, H), "From behind the sofa, Rei unfolds a blanket as Hina builds a cushion stack."),
            (
                CLUB_CAST,
                "Close handheld selfie with Nani nearest the lens and everyone squeezing in.",
            ),
        ),
    ),
    (
        "snack_wars",
        (
            ((R, S), "Through noodle steam, Rei and Souta lift their chopsticks in unison."),
            ((H, N), "Hina catches a rolling mandarin as Nani's wand lights the bowl from below."),
            ((N, H), "A snack tower tilts over Nani's head while Hina steadies the plate."),
            ((R,), "Table-height close-up of Rei rescuing a headphone cable from a tea puddle."),
            (
                CLUB_CAST,
                "Souta measures the last cake slice with a spare ruler as everyone leans in.",
            ),
            ((N,), "Nani at the end of a trail of springy rice cakes, one stuck to her hat brim."),
        ),
    ),
    (
        "sleepyheads",
        (
            (
                (H,),
                "Hina peeks from a tightly rolled patchwork blanket, camera clasped at her chin.",
            ),
            ((R,), "Rei asleep in profile by the projector fan, headphones lit by the CRT."),
            (
                CLUB_CAST,
                "A low, wide sofa tableau. Four tired faces deny sleep in different poses.",
            ),
            (
                (S, R),
                "Souta nods off while sketching cable routes; Rei catches the sliding pencil.",
            ),
            ((H, R), "Hina and Rei wake on opposite sides of the same oversized cushion."),
            (
                (N, H),
                "Two friends slumped back-to-back under a blanket, using each other as support.",
            ),
        ),
    ),
    (
        "genre_glitch",
        (
            (
                (N,),
                "Nani arcs above a confetti city in an original asymmetric lilac-and-white "
                "magical-girl dress with gold star epaulettes and an orbit halo. Preserve her "
                "canonical face and pixel hair. Replace the everyday hat and cape for this scene.",
            ),
            (
                (S,),
                "Souta in an original mecha cockpit, equipment strap over a teal flight suit.",
            ),
            (
                CLUB_CAST,
                "Rei leads the way through a book-shaped portal. Put her in the front plane "
                "with her travel cloak spread out and the others a full step behind her.",
            ),
            (
                (H,),
                "Side-on relay finish. Hina leans for the tape in an original amber club jersey.",
            ),
            (
                (R,),
                "Rei examines a burnt toast clue under a desk lamp in an original detective coat.",
            ),
            (
                CLUB_CAST,
                "Playful battle poses amid speed lines. Souta wears a moss sparring jacket "
                "and teal wraps, Nani a navy dojo coat, Hina a cream star-striped track jacket "
                "and Rei a charcoal warmup vest. Use these original costumes in this scene.",
            ),
        ),
    ),
    (
        "midnight_wishes",
        (
            (
                CLUB_CAST,
                "Nani raises her glass toward a silent countdown shown by lights in the window.",
            ),
            ((H, R), "Hina slides a ribboned present across the kotatsu to a quietly smiling Rei."),
            (
                (N, S),
                "Nani and Souta compare folded fortune slips at a snowy shrine rack in blue hour.",
            ),
            (
                (H,),
                "Hina drafts a postcard beside her instant prints. Set the shot over her shoulder.",
            ),
            (
                CLUB_CAST,
                "Nani faces a wishing tree while friends hang blank slips at different heights.",
            ),
            (
                (R, S),
                "Rei and Souta leave paired footprints past an amber streetlamp in the snowfall.",
            ),
        ),
    ),
    (
        "first_sunrise",
        (
            (
                (R, H),
                "Distant street-level view. Rei and Hina are small against a peach winter sky.",
            ),
            ((S, N), "Vending-machine reflection frames Souta handing Nani a steaming can."),
            (CLUB_CAST, "Wide rooftop with the club looking into the first gold edge of daylight."),
            ((H, R), "Hina and Rei laugh as the wind tangles both ends of a long shared scarf."),
            (
                CLUB_CAST,
                "Portraits in profile follow a stripe of sunlight across the clubroom wall.",
            ),
            (CLUB_CAST, "A casual group snap beside the projector, with Souta holding the remote."),
        ),
    ),
)

# Each shot describes only what is visible at that chapter's unlock.
STORY = (
    (CLUB_CAST, "Hina unfurls a watchlist as the club debates from the floor of a sparse room."),
    (CLUB_CAST, "Nani corrals springing enchanted rice cakes before they reach Souta's cables."),
    (CLUB_CAST, "Hina photographs through a lens cap. Rei and Nani slump as the projector dies."),
    (
        CLUB_CAST,
        "Genres collide in a crooked projection. Souta takes his bag and heads up the stairs.",
    ),
    (
        (R, H, N),
        "Rei finds Souta's untouched noodles beside a vacant cushion. Hina checks instant photos "
        "as Nani calls into the hallway. Souta is offscreen and absent from the composition.",
    ),
    (
        (S, R, H, N),
        "Rooftop reunion at sunrise. Souta stands by the repaired projector. Rei brings his "
        "still-warm noodles. Hina beckons Nani closer, with winter sky behind all four.",
    ),
    (CLUB_CAST, "Mock awards. Hina presents the spare cable wearing a medal to the amused club."),
    (
        CLUB_CAST,
        "All six companions sleep on a quilt. Hina lowers her camera and Rei signals quiet.",
    ),
    (
        CLUB_CAST,
        "Formal timer photo in the completed clubroom. All four club members and six pets are "
        "distinct and evenly lit. Keep every head, ear and paw away from the frame edges.",
    ),
)

FRIENDSHIP = {
    N: (
        "Nani Pix",
        "Nani mends a broken warming spell at a tray of enchanted snacks, cheeks lit by her wand.",
        "Nani holds up a mended star-shaped cookie with a neat pixel halo beside the amber stove.",
        "Nani smiles confidently, waist-up with her wand at ease and her hat fully visible.",
    ),
    H: (
        "Hina Tachibana",
        "Hina sorts curled instant photos on the rug and grins at a candid tucked under her wrist.",
        "Hina holds her camera at waist height beside a softly blurred photo wall.",
        "Hina beams into the lens, both braids and her gold star clips fully visible.",
    ),
    R: (
        "Rei Kurosawa",
        "Rei places a folded blanket on a spare cushion and quietly nudges a tea mug toward it.",
        "Rei keeps a seat warm by a winter window, headphones around her neck and a cup in hand.",
        "Rei's slight smile softens her familiar deadpan, with headphones framing her plum bob.",
    ),
    S: (
        "Souta Amamiya",
        "Souta solders a disconnected projector cable under a lamp with tools laid out neatly.",
        "Souta coils the repaired cable neatly and raises a hand in a small, relieved salute.",
        "Souta looks up from his workbench, teal glasses and equipment strap clearly visible.",
    ),
}
