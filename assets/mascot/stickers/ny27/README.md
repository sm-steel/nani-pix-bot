# NY27 sticker production

This local pipeline prepares [#535](https://github.com/sm-steel/nani-pix-bot/issues/535) for the existing pack. See [the owner checklist](owner-checklist.md) for handoff and [Telegram’s static sticker requirements](https://core.telegram.org/stickers).

Run commands from the worktree root using the root mise configuration and locked uv environment. Create a local staging directory named `work` with a `cutouts` subdirectory. Keep generated working files out of commits.

| Step | Command |
|---|---|
| Check live inventory | `mise exec -- uv run --locked python -m scripts.ny27_stickers inventory --output work/inventory.json` |
| Write API jobs after the canonical cast is approved | `mise exec -- uv run --locked python -m scripts.ny27_stickers jobs work/jobs.json` |
| Request selected candidates with canonical masters in the parent checkout | `mise exec -- uv run --locked python -m scripts.ny27_stickers generate work/candidates 01 --reference-root ../..` |
| Finish approved source cutouts | `mise exec -- uv run --locked python -m scripts.ny27_stickers export work/cutouts work/batch` |
| Validate the finished batch | `mise exec -- uv run --locked python -m scripts.ny27_stickers validate work/batch` |
| Review the numbered sheet | `mise exec -- uv run --locked python -m scripts.ny27_stickers sheet work/batch work/contact-sheet.png` |
| Recheck inventory with exact pixel comparisons and render the existing pack for review | `mise exec -- uv run --locked python -m scripts.ny27_stickers inventory --batch work/batch --output work/inventory.json --existing-sheet work/existing-pack.png` |
| Assemble the owner archive after review | `mise exec -- uv run --locked python -m scripts.ny27_stickers package work/batch work/ny27-stickers.zip` |

Inventory reads `BOT_TOKEN` from the process environment or this worktree’s `.env`. It also accepts `TELEGRAM_PROXY_URL` from the same locations. A report without a batch checks capacity and emoji overlap. With a batch it also compares exact visible pixels against each static pack entry. Re-encoded or modified art and animated entries require visual comparison. The command exits with status 1 when capacity is insufficient, it finds an exact candidate duplicate, or the lookup fails.

Jobs combine [the ordered manifest](manifest.json), [the shared prompt](prompt.txt) and each scene’s references. The `generate` command uses `gpt-image-2.6-sunburst` through the shared `scripts.ny27_art.platform` client. During parallel worktree production, add the art worktree root to `PYTHONPATH` and load the approved Platform key and proxy into the same process. Nani Pix uses both mascot references, club members use `assets/mascot/club/<name>/master.png`, groups also use `assets/mascot/club/lineup.png`, and companions use `assets/mascot/companions/<key>/master.png`. Paths resolve against `--reference-root`, which defaults to the current checkout root.

Keep the full-size approved transparent cutouts as `work/cutouts/01.png` through `24.png`. Export resizes each silhouette, applies a white outline and a subtle shadow, and writes the batch to a new `stickers` directory. Export selected numbers with `--numbers` and review them with `sheet --partial`. Validation and packaging require the full batch and check static WebP, alpha and clear edges, longest side of 512 px, the 512 KiB ceiling, all 24 filenames and exact visible-pixel duplicates.
