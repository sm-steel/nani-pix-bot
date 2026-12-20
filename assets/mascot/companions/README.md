# One More Episode companion references

The [prompt manifest](prompts.json) defines the six companion designs, eight reactions, bond variants and portraits. Use the [club art workflow](../club/README.md) for credential setup and local candidate review.

```sh
mise exec -- uv run --locked python -m scripts.ny27_art manifest companions
mise exec -- uv run --locked python -m scripts.ny27_art generate companions/mochi/master
mise exec -- uv run --locked python -m scripts.ny27_art approve companions/mochi/master
mise exec -- uv run --locked python -m scripts.ny27_art generate companions/mochi/idle
mise exec -- uv run --locked python -m scripts.ny27_art sheet companions
mise exec -- uv run --locked python -m scripts.ny27_art approve companions/mochi/idle --anchor 512 384
```

Inspect the masters first and reuse each approved master for all of that companion's derivatives. Check the 66 entries in `.ny27-art/companions-contact.png` against their masters. Inspect silhouette, species, colors, expression, and alpha on both backgrounds at phone scale, then open the full-size candidate to check the edges and crown.

For each reaction and bond appearance, replace the example coordinates with the candidate's actual crown attachment point in source pixels, measured from the top left. Approval places that point at `(256, 192)` on the exported 512 × 512 canvas and rejects transformations that would clip the sprite. Pass the same `--scale` between zero and one for all registered poses of a companion when extra margin is needed. Approve portraits without an anchor.

The six source masters live here. The 60 runtime PNGs live under `src/nani_pix_bot/assets/seasons/newyear_1/companions/`. Use the relative season asset key `companions/<key>/<pose>.png` for reactions, `bond` and `portrait`. The [registration measurements](registration.json) record the source coordinates and scale used for export. The [contact sheet](contact-sheet.webp) shows all 66 assets and phone-scale profile, room and stage previews.
