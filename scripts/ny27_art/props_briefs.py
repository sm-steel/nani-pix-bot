"""Original art direction for the New Year achievement emblems and collectibles."""

EMBLEMS = {
    # Marathon
    "sneakers": "Two crossed ivory running shoes with peach soles and indigo lace loops.",
    "calendar": "A spiral flip calendar with a mint tab and three amber squares across the grid.",
    "chips": "An open crimson chip bag with two curved golden crisps rising from its mouth.",
    "seat": "A red velvet cinema chair, straight on, with broad amber armrests.",
    "clock": "An indigo wall clock with peach hands past midnight and a crescent highlight.",
    "thermos": "A pine-green vacuum flask with the cap beside it and one warm steam curl.",
    "reel": "A silvery film reel with a short indigo film tail curling underneath.",
    "sunrise": "A peach sun halfway above two indigo ridges and a single melting snow cap.",
    # Glitches
    "eyes": "Two wide cream eyes with cyan irises and tiny square white catchlights.",
    "antenna": "A squat rooftop aerial with a bold V silhouette and two cyan signal bands.",
    "prism": "A lavender triangular prism splitting one ivory ray into three offset color bands.",
    "wrench": "A chunky indigo open-ended wrench tilted beside a single amber hex nut.",
    "tape": "A strip of matte pink gaffer tape folded over a dark film frame.",
    "dial": "A ribbed CRT tuning knob with an amber pointer and three cyan calibration dots.",
    "alarm": "A sleepy mint twin-bell alarm clock propped on its side, with peach bells.",
    "remote": "A charcoal remote with an oversized mint channel rocker and red power dot.",
    # Album
    "portfolio": "An open indigo portfolio with two fanned peach and ivory animation cels.",
    "binder": "A standing teal ring binder with six colored divider tabs and a rounded spine.",
    "print": "One ivory instant print with a peach sky and vestigial cyan ink along its edge.",
    "noodles": "A striped coral noodle bowl with two crossed chopsticks and one steam knot.",
    "mask": "A lavender theater mask turning toward a half-hidden smiling amber mask.",
    "lock": "An indigo padlock with a gold keyhole in the shape of a tiny four-point star.",
    "owl": "A plump cream owl in silhouette with round indigo eyes and tucked wings.",
    "frames": "Two offset metal picture frames holding a peach dawn and an indigo moon.",
    # Gameplay
    "microphone": "A retro amber microphone with a mint grille on a short concert stand.",
    "clipboard": "An indigo clipboard with a cream sheet, three amber ticks and a chunky clip.",
    "thread": "A taut coral thread with two frayed ends and one gleaming central strand.",
    "spotlight": "A studio lamp angled down into one compact triangular pool of peach light.",
    "dominoes": "Two indigo dominoes leaning back to back with bold ivory pips.",
    "lens": "A low, wide camera lens with five teal aperture blades around an amber reflection.",
    "arrow": "A thick persimmon U-turn arrow with a single sharp asymmetric point.",
    "sofa": "A low plum three-seat sofa with four small, staggered amber cushions.",
    # Companions
    "paw": "A single coral paw impression with four separate toe pads and a bold central pad.",
    "heart": "A peach heart clasp made of two interlocking enamel halves with a gold seam.",
    "leash": "A jade leash in a loose loop, with a large copper snap hook exiting at lower left.",
    "bow": "A plum grosgrain bow with broad loops, a square knot and two short notched tails.",
    "moon": "A bent cream crescent cradling a small folded midnight-blue pet blanket.",
    "double_paw": "Overlapping apricot and cyan paw impressions, with both sets of toes readable.",
    "snowflake": "A six-point ice-blue snow crystal with thick, evenly spaced branches.",
    "pixels": "Two offset stepped pixel clusters, one cyan and one fuchsia, with tiny white gaps.",
    # Rooms
    "brush": "A wide ochre decorating brush slanting across a mint swatch with one tidy drip.",
    "plinth": "An empty plum museum pedestal with stepped feet and an ivory top slab.",
    "door": "An ajar vermilion apartment door with a golden wedge of warm light in its opening.",
    "signature": "A cream pen nib over a single sweeping coral ink flourish with no letters.",
    "museum": "A glass vitrine with two colored exhibit silhouettes and amber feet.",
    "chandelier": "A three-arm brass chandelier with broad teardrop bulbs and minimal pendants.",
    "projector": "A mint tabletop projector with a circular glass lens and a compact blue beam.",
    "keys": "Three distinctly cut antique keys on one oval rose-gold ring.",
    # Friendship
    "circle": "Four colored enamel beads locked into a round, clasped friendship ring.",
    "ribbon": "Two magenta ribbon ends meeting in a flat pink friendship knot.",
    "wand": "An indigo arcade wand tipped with a peach pixel star and an offset cyan spark.",
    "star": "A single five-point amber captain's pin with a small orange enamel inset.",
    "headphones": "Lilac headphones with dark cushions folded inward in a horseshoe shape.",
    "pliers": "Compact yellow-handled pliers half open, with wide blunt chrome jaws.",
    "bouquet": "Four big winter blossoms wrapped in lilac paper and bound with a narrow teal cord.",
    "birds": "Two tiny ivory origami birds facing away from their shared amber paper fold.",
    # Gifts
    "box": "An indigo cubic parcel wrapped with a contrasting cream cross ribbon and compact loop.",
    "hand": "A single palm-up mitten-shaped hand lifting a square mint clue tile.",
    "confetti": "A torn peach party cone releasing five large differently shaped paper pieces.",
    "coin": "Two offset amber coins with clean beveled edges and a single four-point stamp.",
    "sled": "A russet courier sled with copper runners, a taut cord and a tiny teal parcel.",
    "spark": "Two intersecting cyan and peach lightning sparks creating one white central glint.",
    "envelope": "Two cream envelopes tucked in opposing directions, with different wax seals.",
    "mitten": "One rounded mint mitten with a white fur cuff and plum blanket stitch.",
    # New Year
    "slip": "A slender folded ivory fortune slip with two ink dashes and a vermilion seal.",
    "hanger": "A curved cedar coat hanger with a brass hook and a trailing indigo cloth tag.",
    "page": "A single torn-off calendar page with an embossed amber sun instead of a date.",
    "bag": "A cobalt paper shopping bag with rope handles and a broad pink crescent emblem.",
    "bells": "Two plum and copper bells tilted toward each other, with arrested clappers.",
    "list": "A rolled peach checklist tied at bottom with visibly ticked ivory boxes.",
    "mandarin": "A half-peeled mandarin with a thick spiral peel and a single jade leaf.",
    "fuji": "A symmetrical indigo Mount Fuji silhouette with a pale snow peak and pink dream mist.",
}

BORDERS = {
    "bronze": "An antique copper circular rim with one broad lozenge at the base.",
    "silver": "A cool silver circular rim with two balanced wide icy notches at the base.",
    "gold": "A yellow gold circular rim with three bold peach inlays at the base.",
}

GOLDEN_REMOTE = (
    "A tall gold remote with rounded corners, dark indigo D-pad and peach power bead, "
    "upright on a low dark oval pedestal."
)
TROPHIES = {
    "golden_remote": GOLDEN_REMOTE,
    "engraved_remote": f"{GOLDEN_REMOTE} Add a wide blank silver engraving plate to its base.",
    "crystal_snow_globe": "A clear faceted globe with an icy fir tree and seven flecks on walnut.",
    "platinum_mandarin": "A silver mandarin with segmented surfaces and two mint metal leaves.",
    "last_cup_noodles": "A tall ivory instant-noodle cup with a torn foil lid and one noodle curl.",
    "broken_projector": "An indigo projector with a crooked reel and a copper repair clamp.",
    "golden_kotatsu": "A small gold kotatsu with an angular quilt and a peach mandarin on top.",
    "animation_archive": "A miniature stack of three steel film cans with enamel index tabs.",
    "companion_keeper": "A silver paw sculpture with six differently colored enamel inlays.",
    "marathon_medal": "An amber octagonal medallion with an ivory laurel and indigo neck ribbon.",
    "midnight_champion": "An indigo crown on a tall pedestal with a crescent and peach finials.",
    "true_ending_crystal": "A pale upright faceted crystal encoding a bright sunrise in its core.",
    "new_year_memorial": "A brass standing arched window with a firework above snowy rooftops.",
    "engraved_coin": "A gold standing coin with a raised open hand and blank silver nameplate.",
    "engraved_clapperboard": "A slate clapperboard with a striped lid and blank silver nameplate.",
}

BOND_TROPHIES = {
    "mochi": "Ivory ceramic Mochi curled like toasted mochi on a caramel-glazed stone base.",
    "mikan": "Glazed amber Mikan curling its segmented tail around a carved ivory blossom.",
    "yuki": "Clear Yuki with a raised snow crystal, bordered by a mint-to-lilac aurora edge.",
    "glitch": "Stepped purple Glitch in enamel blocks with a thin chromatic offset.",
    "kotatsu": "Small gilded Kotatsu casting with rust enamel quilt and one orange ember.",
    "hoshi": "Midnight Hoshi statuette with a handful of connected gold stars along the flank.",
}

WRAPPING = "A plum cube with ivory diagonal snow flecks, copper cross ribbon and jade seal."
GIFTS = {
    "wrapped": f"{WRAPPING} Show the sealed box with its compact tied bow intact.",
    "opened": f"{WRAPPING} Tip the lid behind the same box, with ivory tissue and amber light.",
    "music_box": "An open walnut music box with a tiny brass rotating winter fir over teal velvet.",
    "snow_lantern": "A hexagonal brass lantern with frosted facets and a peach flame inside.",
    "toy_train": "A claret toy steam engine with warm brass wheels and a tall mint chimney.",
    "paper_crane": "An ivory origami crane with a coral underside and crease-defined wings.",
    "nani_postcard": "Nani Pix writes a wish at an amber desk beside an indigo pixel CRT.",
    "hina_postcard": "Hina leans over a peach postcard with an energetic bent elbow and star seal.",
    "rei_postcard": "Rei writes quietly beside a cool indigo window and one cup of tea.",
    "souta_postcard": "Souta writes at a repair bench, beside a neatly coiled wire and task lamp.",
    "ribbon": (
        "A short arcing amber satin ribbon with wide curled ends. The ribbon is the entire "
        "artwork. Leave the space above it empty. Exclude people, faces, hands and portraits."
    ),
    "candy": "A single peach-and-cream spiral sweet in a clear wrapper with indigo twisted ends.",
    "surprise": "A coral reaction burst with three rising amber rays and an open circular center.",
    "gratitude": "An ivory envelope with a peach heart seal and two small mint light accents.",
    "ornament": (
        "A flat indigo bauble with a brass cap and a pale horizontal blank serial band. "
        "Center the band in the full silhouette and give it half the ornament's width."
    ),
}

UNIVERSAL = {
    "scarf": "A short peach neck scarf with one broad tassel falling on viewer's right.",
    "bell": "An amber jingle bell with a jade fabric collar tab for the near shoulder.",
    "earmuffs": "Two warm ivory ear pads joined by a slim indigo over-head band.",
    "star": "A clipped four-point gold star with a tiny copper hinge for the near temple.",
}

SHOP = {
    "mochi": ("beret", "A plum beret with a low angled crown, peach stem and ivory piping."),
    "mikan": ("leaf_crown", "A short crown of three waxy citrus leaves with rounded copper tips."),
    "yuki": ("mittens", "Two tiny navy mittens with mint cuffs suspended from an ivory cord."),
    "glitch": ("visor", "A stepped mint CRT visor with a thick purple brow edge and cyan lens."),
    "kotatsu": (
        "cape",
        "One short flat cinnabar shoulder cape with an amber clasp and a cream hem. "
        "Show only the draped garment. Exclude a hood, horns, a head and all anatomy.",
    ),
    "hoshi": (
        "halo",
        "A luminous slim amber elliptical halo suspended between and above the ears.",
    ),
}

BOND = {
    "mochi": (
        "bow",
        "A small caramel gingham bow with toasted edges and a peach bell-shaped knot.",
    ),
    "mikan": ("blossom", "A five-petal ivory citrus blossom clip with a peach enamel center."),
    "yuki": ("crystal", "A compact opalescent faceted icicle clip with lavender prismatic edges."),
    "glitch": ("antenna", "A bent pixel whip antenna with a bright cyan square tip and dark base."),
    "kotatsu": ("blanket", "A cinnamon plaid blanket flap with ember stitching and a folded hem."),
    "hoshi": ("comet", "A four-point comet hair clip with a pale gold tail angled upward."),
}
