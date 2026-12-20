# One More Episode club references

The [prompt manifest](prompts.json) defines the club's canonical appearance and voice. Use the approved masters from this directory and the [Nani Pix references](../README.md) for seasonal art.

Run commands from the repository root with the pinned toolchain. Supply the configured OpenAI Platform credential through the process environment as `OPENAI_API_KEY`.

Set `NY27_OPENAI_PROXY` to an approved proxy URL when proxy routing is required. This route uses Windows `curl.exe` and passes the authorization header through standard input.

```sh
mise exec -- uv run --locked python -m scripts.ny27_art manifest
mise exec -- uv run --locked python -m scripts.ny27_art generate club/hina/master
mise exec -- uv run --locked python -m scripts.ny27_art sheet
mise exec -- uv run --locked python -m scripts.ny27_art approve club/hina/master
```

Generate and review the three masters first. Inspect the candidate PNGs at full size and `.ny27-art/club-contact.png` on both backgrounds before approving each image. Check faces, hands, silhouettes, colors, prop placement, relative heights, transparency and separation. Remove a rejected candidate from the ignored `.ny27-art/candidates/` directory before regenerating its key.

Generate each turnaround, expression panel and palette from its approved master. Generate the lineup with all three approved masters and both Nani Pix references. Commit the 13 approved PNGs and retain a completed contact sheet locally as review evidence. Use the lineup alongside the relevant individual references in later group scenes.
