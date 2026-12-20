# Architecture

## Overview

A Python Telegram bot running a single guessing game in one topic of one
group chat. A player DMs the bot a screenshot — or sends `/newgame` and
picks one from a provider's gallery instead — and identifies its anime
(see `MECHANICS.md` for exactly how); the bot pixelates it hard and posts
it into the group's game topic, then progressively reveals clearer
versions as wrong `/guess` attempts accumulate, until someone's right,
the stages run out, or a 2-day timeout fires. See `CLAUDE.md` for repo
layout and coding conventions, `MECHANICS.md` for the game rules
themselves; this doc covers the system design.

```mermaid
flowchart LR
    Telegram["Telegram servers"]
    subgraph Host["your Docker Compose host"]
        direction LR
        Bot["bot<br/>(container)"] --- MariaDB[("mariadb<br/>(container)")]
    end
    Telegram <-->|"optional proxy"| Bot
```

No web-facing component exists (no admin panel, no reverse proxy or SSO
involvement) — this bot is Telegram-only.

## Infrastructure

- **Docker Compose stack:**
  - `bot` — built from the repo `Dockerfile` (uv-based Python image).
  - `mariadb` — official `mariadb:11` image, data in a named volume. Not
    installed on the host — deliberately containerized like everything
    else this bot needs.
- **Telegram connectivity:** most hosts can reach `api.telegram.org`
  directly and don't need anything extra. If yours can't (geo-blocked,
  firewalled, etc.), the bot can route *all* Telegram API traffic — both
  `getUpdates` long-polling and outgoing `send*` calls — through an HTTP
  proxy instead, configured via the optional `TELEGRAM_PROXY_URL` env var
  (`http://<user>:<pass>@<proxy-host>:<proxy-port>`), applied to
  `ApplicationBuilder`'s `proxy` and `get_updates_proxy`. See
  the user's guide's Self-hosting pages
  (`docs/site/src/content/docs/self-hosting/`) for setup.
- **AniList and Shikimori connectivity.** AniList uses the shared direct search client. Shikimori uses that client by default and sends GraphQL requests to `shikimori.io`. Setting `SHIKIMORI_PROXY_URL` gives Shikimori GraphQL and screenshot requests a dedicated HTTPS-only client with TLS verification. The optional `SHIKIMORI_FALLBACK_PROXY_URL` is tried after a transport error from the primary proxy.
- **Tenrai connectivity — may need the same optional proxy:** Tenrai
  needs no API key — its public tier (120 RPM / 4 RPS / 40,000 RPD) is
  far more than this bot's call volume needs, see
  `services/search/tenrai.py`'s module docstring — but `api.tenrai.org`
  may still be blocked or unreachable on some hosts, the same risk
  TMDB's paragraph below describes for `api.themoviedb.org`.
  Tenrai is therefore always talked to through a client `app.py` builds
  with `TELEGRAM_PROXY_URL` configured too. It connects directly when
  that variable is unset.
  `commands/dm_start/screenshot_gallery.py`'s screenshot download
  therefore routes through `_client_for_source(context, provider)` (the
  same client `tenrai.py` itself uses) for a Tenrai pick, exactly as it
  does for TMDB below — a Tenrai screenshot pick would otherwise fail if
  a proxy is actually needed on your host.
- **TMDB connectivity — may need the same optional proxy:** TMDB
  requires its own API key regardless (see below), but on some hosts
  `api.themoviedb.org` and its image CDN (`image.tmdb.org`) may also be
  blocked or misresolve outright (e.g. resolving to loopback instead of
  timing out, which can be confirmed with `getent hosts`/`resolvectl
  status`). If that happens, routing the same request through
  `TELEGRAM_PROXY_URL` (if you've set one) should resolve and connect
  fine. TMDB is therefore always talked to through a client `app.py`
  builds with that same proxy configured, or directly when
  `TELEGRAM_PROXY_URL` is unset. A TMDB API key (a v4
  "Read Access Token") needs to be issued from themoviedb.org and placed
  in `.env` — TMDB search/screenshots are optional; without a key,
  everything else still works.
  `commands/dm_start/screenshot_gallery.py`'s screenshot download
  therefore routes through `_client_for_source(context, provider)` (the
  same client `tmdb.py` itself uses), not a bare client — a TMDB
  screenshot pick would otherwise fail if a proxy is actually needed on
  your host.
- **MAL (MyAnimeList) connectivity — may need the same optional proxy,
  and the whole feature is optional:** MyAnimeList's own OAuth +
  REST API (`myanimelist.net`/`api.myanimelist.net`) powers the
  optional "My MAL List" identification method (see `MECHANICS.md`'s
  "Linking a personal MyAnimeList account"). Unlike TMDB above, there's
  no bot-wide API key/header to preset — every player has their own
  per-request Bearer access token, added per call by
  `services/search/mal_user.py`, not on the client itself. `app.py`
  still builds `mal_client` with `TELEGRAM_PROXY_URL` configured,
  mirroring `tenrai_client`/`tmdb_client` above, for hosts where
  `myanimelist.net`/`api.myanimelist.net` need the same proxy path —
  again a no-op if you haven't set `TELEGRAM_PROXY_URL`. The whole
  feature is gated behind four env vars set together (`MAL_CLIENT_ID`,
  `MAL_CLIENT_SECRET`, `MAL_REDIRECT_URI`, `MAL_TOKEN_ENCRYPTION_KEY` —
  see `.env.example`): with any of them unset (or with
  `MAL_TOKEN_ENCRYPTION_KEY` set to something that isn't a valid Fernet
  key, which `app.py` constructs once at startup to check), the
  method-picker's sixth button never renders and `/linkmal` replies that
  linking isn't configured — the same "optional, cleanly absent without
  it" shape TMDB's own paragraph above describes. That gate is one
  predicate, `commands/helpers/mal_config.py`'s `mal_configured`, which
  every caller asks rather than spelling out its own subset of the four
  keys; `app.py` logs a `WARNING` at startup when it sees some-but-not-all
  of them, so a half-configured deploy says so at boot instead of
  stranding the first player who tries to link.
- **OAuth redirect page (`docs/site/public/mal-callback.html`):** MyAnimeList's
  OAuth flow needs somewhere to send the player's browser back to once
  they approve access, and this bot has no web-facing component of its
  own to serve one (see "Overview" above). `docs/site/public/mal-callback.html` is
  a static, dependency-free page — reads the `code` MyAnimeList
  appended to its own URL's query string, displays it, offers a copy
  button — meant to be served via **this repo's own GitHub Pages**
  rather than by the bot: Astro copies it unchanged into the user's
  guide site, which `docs.yml` deploys. `MAL_REDIRECT_URI` (`.env`) must point at
  wherever that page ends up served and must exactly match the
  redirect URI registered with the MAL app. **Setting GitHub Pages'
  source to GitHub Actions (Settings → Pages → Source: GitHub Actions)
  is a manual, one-time repo-settings step the maintainer must still do
  themselves** — `docs.yml` deploys, but can't switch that setting on. See
  the user's guide's MyAnimeList linking page
  (`docs/site/src/content/docs/self-hosting/myanimelist.mdx`).
- **Group admin permission:** the bot needs the group's "Pin messages"
  admin permission for the pinned-current-image behavior (see
  `MECHANICS.md`'s "Pixelation stages" section) to actually take effect.
  Without it, `pin_chat_message`/`unpin_chat_message` calls fail
  silently (logged at `WARNING`) rather than blocking anything — the
  game still works, it just never gets a pinned image.

## Component boundaries

```
commands/        →  services/  →  models/
commands/helpers/   (game rules)  (persistence)
jobs/            (Telegram)
(Telegram, JobQueue)
```

- **`commands/`** — one module per Telegram command. Parses the `Update`,
  calls into `services/`, formats the reply. No game rules live here.
- **`commands/helpers/`** — Telegram-aware plumbing shared by more than one
  command file (topic/DM scoping checks, inline-keyboard builders, bot
  command-menu registration, shared formatting). Two exceptions to the
  "no handlers here" rule: `player_tracking.py` and `log_scope.py` (see
  "Handler groups").

### Handler groups

Every handler `app.py` registers goes into PTB's default group (`0`)
except two `TypeHandler(Update, …)` pre-handlers. PTB walks groups in
order and, unless a callback raises `ApplicationHandlerStop`, carries on
to the next, so both run on *every* update before the normal command
handlers:
- `log_scope.bind_update` in group `-2` (`app._LOG_SCOPE_GROUP`) resets
  the structured log context (`log_context.py`, #230) to this update's
  user, chat and thread. It resets rather than adds because PTB handles
  updates one after another in the same task, so the previous update's
  game and user would otherwise carry over.
- `player_tracking.remember_user` in group `-1`
  (`app._PLAYER_TRACKING_GROUP`), described below.

Its job is to create-or-refresh the update sender's `players` row, which
is what `/correct @username` and `/skip @username` resolve their typed
handle against. It's a pre-handler rather than a `get_or_create_player`
call inside each command because those two lookups have to work for
someone the bot has only ever *seen* — a person who answered a round in
plain prose in the game topic is exactly who `/correct` is for, and is
exactly who no command handler would ever have recorded.
- **`jobs/`** — JobQueue-driven background timers. Telegram-aware like
  `commands/`, but its entry points are scheduled callbacks invoked by
  PTB's `JobQueue`, not `CommandHandler`/`CallbackQueryHandler`s registered
  against a user action — a genuinely different shape, so it's a sibling
  package rather than living under `commands/` despite depending on the
  same `services/`/`models/` layers. The queue runs every job however late
  it's due (`misfire_grace_time=None`, set in `app.py`): jobs are armed in
  `_post_init` before the scheduler starts, and overdue deadlines re-armed
  at startup are clamped to 0 — with APScheduler's default 1 s grace, a
  slow start silently dropped them, and a one-shot job that is dropped is
  gone until the next restart (issue #336).
- **`services/`** — the game logic, framework-agnostic (no
  `python-telegram-bot` imports). This is what unit tests target.
- **`models/`** — SQLAlchemy ORM models, one module per table. Columns and
  relationships only — if a model needs a method beyond what SQLAlchemy
  itself generates, that logic belongs in `services/` instead.

This separation exists so guess-matching and pixelation math can be tested
as plain Python without a Telegram update or a live DB. See "Where things
are" below for what's actually in each of these.

### Where things are

The full directory/module layout — moved here from `CLAUDE.md` since it's
architecture, not day-to-day workflow. Each `commands/`/`services/`
subpackage's own `__init__.py` docstring (`dm_start/`, `game_flow/`,
`services/game/`, `services/search/`, `services/settings/`) is the more
detailed, load-bearing version of what's summarized here — if the two ever
disagree, trust the docstring and fix this tree, not the other way around.

```
src/nani_pix_bot/
  config.py       # env/.env loading — the only place that reads os.environ
  db.py           # SQLAlchemy engine/session factory, session_scope();
                   # the engine pre-pings/recycles pooled connections so
                   # one MariaDB dropped after 8h idle isn't reused (#194)
  logging_config.py  # loguru setup, redirects PTB's stdlib logging into it;
                   # its filter masks every .env secret (Config.secret_values())
                   # in messages, extra fields and exception chains, plus
                   # anything token-shaped (#184). LOG_FORMAT picks the
                   # text sink ([game 88 | 2 @bob] prefix) or the JSON
                   # sink (one flat object per line, #230)
  log_context.py  # the structured log context (#230): a ContextVar reset
                   # per update (commands/helpers/log_scope.py) and per
                   # timer job (jobs/timers/_shared.py's job_log_scope),
                   # with game_id bound by services/game/state.py's
                   # lookups; its loguru patcher copies it into every
                   # record's extra
  heartbeat.py    # wraps bot.get_updates so a liveness file is only
                   # touched after a real successful poll — lets
                   # docker-compose.yml's HEALTHCHECK (+ fleet autoheal)
                   # detect the getUpdates connection-pool wedge that a
                   # process can retry-loop through forever otherwise
  app.py          # ApplicationBuilder wiring, handler registration, an
                   # error handler (so network hiccups log at WARNING
                   # instead of vanishing at DEBUG), and re-arming any
                   # pending JobQueue jobs from the DB on startup (see
                   # MECHANICS.md's "Game lifecycle")
  commands/       # one module per Telegram command (thin: parse update,
                   # call a service, format a reply — no game rules here)
    dm_start/     # both game-setup entry points (DM photo, /newgame) and
                   # the shared identification/screenshot-picking/preview
                   # flow that follows either one, split by flow stage
                   # (package's own __init__ re-exports only the PTB
                   # handler entrypoints):
                   #   intake.py      photo_handler — the traditional,
                   #                  photo-first entry point
                   #   newgame.py     newgame_command — the screenshot-
                   #                  less /newgame entry point (picks a
                   #                  screenshot later instead of
                   #                  uploading one first)
                   #   search.py      method selection + AniList/
                   #                  Shikimori/Tenrai/TMDB search-and-pick
                   #   manual.py      manual title/synonym entry
                   #   screenshots.py screenshot-source selection for
                   #                  the /newgame path — the source-
                   #                  selection keyboard and same-/
                   #                  cross-provider resolution up to
                   #                  the point a gallery is first shown
                   #   screenshot_gallery.py  browsing an already-shown
                   #                  gallery (numbered picks, "More
                   #                  screenshots", the "Wrong anime?
                   #                  Search again" cross-provider
                   #                  correction) — split out of
                   #                  screenshots.py once that file's
                   #                  own complexity grew past qlty's
                   #                  threshold
                   #   source_pick.py the screenshot-source button tap:
                   #                  read it, answer it and search/
                   #                  fetch with no session open,
                   #                  commit what that resolved, then
                   #                  send (#292) — split out of
                   #                  screenshots.py for the same reason
                   #   preview.py     the confirmation preview (show/
                   #                  confirm/change-image/research/
                   #                  add-synonym/numbers-count) + the
                   #                  final post to the group
                   #   aliases.py     the background search for more
                   #                  names on the other providers and
                   #                  the creator's checkbox step for
                   #                  them (#347/#348)
                   #   numbers.py     the "do the numbers matter?"
                   #                  answer asked before the preview
                   #                  for a number-heavy title (#345)
                   #   clue_panel.py  the preview's 🖼 clue screenshot panel
                   #                  (#450): mode, upload, remove, the
                   #                  source menu, "Start anyway" on the
                   #                  empty-list warning, and the photo
                   #                  accepted at AWAITING_CLUE_PHOTO
                   #   clue_gallery.py  adding to the author's list from a
                   #                  Shikimori/TMDB gallery (cluegal:)
                   #   clue_screens.py  the panel screen shared by the two
                   #   clue_keyboards.py  their keyboards and callback-data
                   #                  parsers (split out of keyboards.py
                   #                  for qlty's complexity limit)
                   #   keyboards.py   inline-keyboard builders +
                   #                  callback-data constants for all of
                   #                  the above
                   #   _shared.py     helpers used by more than one of
                   #                  them — _start_new_game() (the
                   #                  eligibility-check + game-creation
                   #                  logic both intake.py and newgame.py
                   #                  call), _stage_preview()/
                   #                  _post_preview_album() (needed by
                   #                  every path that ends in "an image
                   #                  now exists for this game": stage
                   #                  in the session, then render the
                   #                  five stages in a worker thread and
                   #                  send after the commit, #161)
                   #   mal_browse.py  everything behind the "My MAL
                   #                  List" 6th method-picker button —
                   #                  unlinked/linked dispatch, the
                   #                  pasted-back OAuth code, and the
                   #                  paginated list browser's own
                   #                  callback handlers (page/pick),
                   #                  including refresh-on-demand for an
                   #                  expired access token. A pick
                   #                  resolves through tenrai.get_by_id
                   #                  and hands off to
                   #                  game_service.stage_result exactly
                   #                  like search.py's own picks — see
                   #                  MECHANICS.md's "Linking a personal
                   #                  MyAnimeList account"
                   #   season_gate.py the season's anime gate on DM setup
                   #                  (MECHANICS.md's "Seasons"): checks
                   #                  a staged result's MAL genres/themes
                   #                  (tags fetched via services/seasons),
                   #                  and on a refusal also clears a
                   #                  catalogue screenshot, resets to the
                   #                  method pick and drops a stale
                   #                  verdict
    game_flow/    # commands that run during (or between) an in-progress
                   # game — grouped for symmetry with dm_start/, though
                   # none of these four is individually large:
                   #   guess.py    /guess — the only handler most
                   #               wrong-guess traffic hits
                   #   correct.py  /correct [@user] — author override
                   #   correct_picker.py  /correct's player menu: this
                   #               round's guessers (#479)
                   #   correct_award.py  what /correct does once its
                   #               target is known, typed or picked
                   #   skip_picker.py  /skip's menu: open the turn or hand
                   #               it to a player (#479)
                   #   skip.py     /skip [@user] — turn handoff when no
                   #               game is running
                   #   stop.py     /stop — DM-only; starter or a group
                   #               admin aborts the current game after a
                   #               Yes/No confirmation (outcome is still
                   #               announced in the group topic)
                   #   bounty.py   /bounty <amount> — topic only, ACTIVE
                   #               game; adds to the pot
                   #   vote.py     the vote buttons on a hard-mode
                   #               ballot (#252): records or changes
                   #               one vote, re-renders the ballot
                   #   sharpen.py  /sharpen — confirm button (requester
                   #               only), then charge and advance
                   #   stage_post.py  the stage-advance announcement,
                   #               shared by /guess and /sharpen (the timers
                   #               can't import commands/)
    tip/          # /tip [@user] [amount] — topic or DM: command.py,
                   # the pickers (views.py), taps (callback.py), the send
                   # and reply (sending.py) (#479)
    leaderboard.py  # /leaderboard — all-time rich table (👑 wins, 💠, 🏆
                   # points, the chosen title in «» after the name) from
                   # players.leaderboard, paged with lb:<page>; topic or DM
    achievements/  # /achievements — group summary + top (__init__.py),
                   # the DM browser with tabs/pages (browser.py), compare
                   # (compare.py), the status -> rich-message markdown
                   # (render.py, every non-syntax string through
                   # md_escape) and the shared helpers/deep link/callback
                   # parsing (common.py). Callback data is
                   # ach:<view>:<owner>:<filter>:<page>[:<other>], parsed
                   # defensively; ids in callbacks and deep links are
                   # capped at 2**63-1
    standings.py  # /standings — live week/month/year champion tables in
                   # one rich message (periods.standings), with two DM
                   # deep-link buttons (/start rules, /start recent)
    status.py     # /status — topic-only manual resync: re-posts the
                   # current stage image (pixelated off the event loop)
                   # with a live caption, or says what's happening when
                   # no game runs; no state change, no re-pin
    history/      # /history — DM-only finished-games list with All /
                   # I played / I hosted / I won tabs and per-game
                   # Record / Guesses tabs (__init__.py), callback data
                   # hist:l:/hist:g: parsed defensively (data.py),
                   # markdown (render.py; the record's clues, bounty,
                   # stages and votes in render_record.py; shared cells
                   # in cells.py); queries in services/game/history.py
    version.py    # /version — DM or topic: the running version over the
                   # current release notes as one rich message, paged back
                   # through earlier releases with ver:<page>
    standings_dm.py  # the DM views behind them: how 🌟 points work
                   # (rendered from periods' constants) and this week's
                   # gains (periods.recent_gains), paged with std:r:<page>
    title.py      # /title — DM-only picker over the titles you earned
    balance.py    # /balance — the caller's 💠 balance, DM or game topic
    currency_config.py  # /pixelconfig — DM-only, admin-gated view/edit of
                   # the currency amounts (services/economy/config.py);
                   # unlike stageconfig.py, allowed mid-game
    partialmatch.py  # /partialmatch — DM-only, admin-gated view/edit of
                   # bot_settings.partial_match_min_letters, how many
                   # matched letters a wrong guess needs before part of
                   # the title is revealed (#250)
    refund.py     # /refund [@user] — DM-only, admin-gated: a paginated
                   # picker of the player's clue purchases, a confirm
                   # step, then services/clues/shop.py's refund() and a
                   # DM to the player (#249)
    refund_picker.py  # /refund's menu of players with refundable
                   # purchases (#479); refund_views.py the purchase list
    setwinner.py  # /setwinner <game id> [@user] — DM-only, admin-gated:
                   # re-finishes an UNSOLVED game through
                   # services/game/refinish.py, or closes a VOTING game's
                   # vote with that winner through jobs/timers/vote.py's
                   # finalize_vote (#253)
    setwinner_picker.py  # /setwinner's menu of the game's guessers (#479);
                   # setwinner_apply.py the shared re-finish/vote close
    shop/         # the private clue shop (#209) — see MECHANICS.md's "Clue
                   # shop". /shop and `/start shop` open it in DM; the 🛒
                   # on stage posts deep-links there
                   #   menu.py       /shop and `/start shop` (open_shop,
                   #                 shared by both): members only, ACTIVE
                   #                 round only, setter refused; renders the
                   #                 offers
                   #   callbacks.py  the `shop:` inline-button router: buy
                   #                 text/screenshot/tile clues (charge and
                   #                 commit first, then deliver; a failed
                   #                 delivery refunds)
                   #   deliver.py    builds and sends text clues (reused by
                   #                 share), image clues and the topic
                   #                 "bought" notice
                   #   images.py     the image clues: fetch + pixelate an
                   #                 extra screenshot (the author's list
                   #                 first in Author's/Both mode, from
                   #                 its stored bytes; before anyone is
                   #                 charged) and render a tile reveal
                   #   keyboards.py  shop menu, 8x8 tile grid (shown only
                   #                 until the round's one tile is chosen;
                   #                 later buyers get that tile directly)
                   #                 and share keyboards, and the
                   #                 callback prefixes
                   #   share.py      the free once-per-clue "share with the
                   #                 group" action
                   #   ofuda_button.py  the menu's "Arm an Ofuda" button
                   #                 (`shop:ofuda:`): arms and redraws the
                   #                 tapper's menu, privately
    mal_link.py   # /linkmal, /unlinkmal — DM-only, self-service (no
                   # admin gate, unlike language.py below), standalone
                   # entry points for personal MyAnimeList account
                   # linking. dm_start/mal_browse.py's 6th method
                   # button is a convenience wrapper around the same
                   # underlying flow, not a replacement for these
    language.py   # /language — DM-only, admin-gated bot language switch
    stageconfig.py  # /stageconfig, /setstageconfig, /setstage — DM-only,
                   # admin-gated view/edit of per-stage pixelation config
                   # (blocked while a game is running; posts a visual
                   # preview on a successful edit)
    gamesenabled.py  # /setgamesenabled — DM-only, admin-gated toggle for
                   # whether a *new* game may be started at all
    setautostart.py  # /setautostart — DM-only, admin-gated toggle for
                   # whether the bot may start a game itself (idle
                   # auto-start, or "overthrow" right after a game
                   # concludes) — built on helpers/admin_toggle.py, same
                   # shape as gamesenabled.py
    quiet_hours.py  # /timezone, /quiethours — DM-only, admin-gated:
                   # the admin's own IANA timezone (Player.timezone) and
                   # the bot-wide quiet-hours window entered in it — see
                   # MECHANICS.md's "Quiet hours"
    inventory.py  # /inventory — DM and the game topic: the caller's clue
                   # tokens and charms (see MECHANICS.md's "/inventory")
    season_shop.py  # /seasonshop — DM-only, group members: the offers,
                   # a preview per offer, then Buy/Back (see MECHANICS.md's
                   # "Season Shop")
    season_pass.py  # /seasonpass — DM-only, group members: the pass view,
                   # the ⭐ Buy Premium button and its confirm (see
                   # MECHANICS.md's "Season Coins, Pass and Premium")
    season.py     # /season — DM-only, admin-gated: status, history, the
                   # runs not yet held, and schedule/start/end/cancel, with
                   # dates typed in the admin's /timezone — see
                   # MECHANICS.md's "Seasons"
    cosmetics.py  # /cosmetics — DM-only: slots, owned items, preview +
                   # Equip/Unequip (services/cosmetics); the title slot only
                   # hints at /title — see MECHANICS.md's "Cosmetics"
    profile/      # /profile — the game topic and DM (members only): the
                   # profile card (banner, title, stamps, counts).
                   # __init__.py the command; card.py the photo +
                   # caption; browse.py the card's ◀ ▶ (roster order,
                   # wrapping) and 👥 Players list, edited in place,
                   # tappable only by whoever sent /profile; edit.py the
                   # ✏️ editor (own card, DM only) for what the card
                   # shows; data.py the prof:… callback data;
                   # someone_else_picker.py the 👥 Someone else picker
                   # (#479); achievements/ has the same for its list
    grant_item.py # /grantitem — admin-gated: give a player an item
                   # (ItemSource.ADMIN)
    grant_item_picker.py  # /grantitem <item id>'s menu of players (#479);
                   # grant_item_apply.py the shared grant
    hexes/        # /hex and /hexes (Halloween): casting (casting.py),
                   # pickers and taps (views.py, callback.py), public
                   # notices (notices.py), opt-out (opt_out.py)
    omikuji.py    # /omikuji (Halloween): today's fortune slip as the
                   # omikuji moment card (text without the art); a kyō
                   # prank drawn in a DM also posts the card to the topic
    candles.py    # /candles (Halloween): the season's 100 Candles counter
                   # card with the progress, next milestone, every boss
                   # state and the viewer's bones as its caption (text
                   # without the art); in the topic and in a DM
    onboarding.py # /start (and `/start shop`, the clue-shop deep link,
                   # `/start ach_<id>`, the achievements one, and
                   # `/start rules`/`/start recent` for standings_dm.py), /help
    helpers/      # shared Telegram-aware plumbing — topic/DM scoping
                   # checks (scoping.py), group-membership + admin checks
                   # (membership.py), the shared player picker (paged
                   # buttons, opener-only taps: player_picker.py) and the
                   # 👥 Someone else button logic (someone_else.py) (#479),
                   # Telegram rich messages (headings,
                   # checklists, tables) sent or edited from markdown,
                   # with md_escape and a plain-text fallback, for the
                   # achievements views and /standings (rich.py), the
                   # ◀ n/N ▶ pager every paged rich message shares, with
                   # its no-op page:x counter (paging.py), the
                   # one inline keyboard genuinely shared across
                   # packages: stop_confirm_keyboard()
                   # (keyboards.py, used by game_flow/stop.py and
                   # stageconfig.py), bot command-menu registration
                   # (bot_menu.py), the one "is MAL linking configured?"
                   # predicate every caller asks (mal_config.py — all
                   # four MAL_* settings or nothing; see the MAL bullet
                   # under "Connectivity" above), the shared
                   # DM-only/admin-gated on/off
                   # toggle-command factory (admin_toggle.py — built to
                   # de-duplicate /setgamesenabled and /setautostart, see
                   # its own docstring), the shared DM reply for /seasonpass and
                   # /seasonshop (dm_view.py), an item's preview send shared by
                   # /cosmetics and /seasonshop (item_preview.py), and the one update callback here
                   # that app.py does register — player_tracking.py's
                   # remember_user (see "Handler groups" below). (Rendering an
                   # Earnings value into reply text lives in
                   # services/economy/messages.py, not here.) Test:
                   # does more than one commands/*.py file need it, or
                   # does it not correspond to an actual /command at all?
                   # Either one means helpers/, not a plain commands/*.py
                   # file (dm_start's own keyboard builders live in
                   # commands/dm_start/keyboards.py instead, since
                   # nothing outside that package needs them).
  jobs/           # JobQueue-driven background timers — Telegram-aware
                   # like commands/, but scheduled callbacks rather than
                   # CommandHandler/CallbackQueryHandlers, so a sibling
                   # package rather than living under commands/
    timers/       # split from a single module (2026-09) once it grew
                   # past qlty's file-total-complexity threshold; every
                   # public name is re-exported from __init__.py, so
                   # existing callers (`from nani_pix_bot.jobs import
                   # timers as timeout_module`) needed no changes:
                   #   __init__.py        rearm_pending_timeouts (touches
                   #                      every submodule below, so lives
                   #                      here rather than in any one of
                   #                      them) + the re-exports
                   #   _shared.py         seconds_until/seconds_until_timeout
                   #                      — pure scheduling math every
                   #                      submodule needs
                   #   quiet.py           @quiet_hours_deferred — wraps every
                   #                      posting timer callback; inside a quiet
                   #                      window it re-schedules the job to the
                   #                      window's end instead of running it
                   #   retry.py           @retry_on_failure — outermost on the
                   #                      same callbacks; a callback that
                   #                      raises is re-scheduled (3x, 1min
                   #                      apart) rather than lost until the
                   #                      next restart (#194)
                   #   current_image.py   post_current_image (the shared
                   #                      "post + best-effort pin" send,
                   #                      decoupled from any caller's own
                   #                      DB transaction — see MECHANICS.md's
                   #                      "Cleanup" note) + clear_image_if_sent;
                   #                      post_stage_image/post_stage_images
                   #                      are the stage-post variants that add
                   #                      the 🛒 clue-shop entry (a URL button;
                   #                      in a HARD MODE album, which can't
                   #                      carry buttons, a caption link),
                   #                      via shop_link_url;
                   #                      post_reveal/post_reveal_pair post
                   #                      an ending as two messages: the
                   #                      pinned reveal, then the unpinned
                   #                      clue album (_post_extras, batched
                   #                      by services/game/reveal_extras.py)
                   #   game_timeout.py    the 2-day absolute timeout
                   #   setup_abandon.py   the 1h setup-abandon timer
                   #   turn_timers.py     the win-turn 15min-reminder/
                   #                      12h-expiry timers
                   #   inactivity.py      the 3h-nudge/6h-auto-advance
                   #                      inactivity timers
                   #   vote.py            the hard-mode vote (#252): posts
                   #                      the answer + ballot, the
                   #                      vote-close-<id> timer (re-armed
                   #                      from games.vote_deadline_at on
                   #                      restart), and finalize_vote —
                   #                      pays out / settles, a no-op if
                   #                      the game is no longer VOTING
                   #   autostart.py       the 24h idle-autostart timer and
                   #                      the "overthrow" trigger fired
                   #                      right after a game concludes —
                   #                      owns the DB write, JobQueue
                   #                      scheduling, and Telegram posting
                   #                      around services/game/autostart.py's
                   #                      pure picking logic; see
                   #                      MECHANICS.md's "Bot-initiated
                   #                      games" section; every ending
                   #                      tries boss.py first
                   #   bot_claim.py       the shared "Nani Pix claims a
                   #                      game" routine (gathered pick ->
                   #                      ACTIVE game + first post):
                   #                      HARD MODE for idle/overthrow, a
                   #                      normal 5-stage game for the boss
                   #                      (which drains the outbox first,
                   #                      announcements.drain)
                   #   boss.py            the Gashadokuro boss start
                   #                      (maybe_start_boss) and its
                   #                      boss-start check job; see
                   #                      MECHANICS.md's "Haunted rounds"
                   #   mal_link_expiry.py the 10min pending-/linkmal-
                   #                      attempt expiry timer — mirrors
                   #                      setup_abandon.py's shape (a
                   #                      scheduled job). Unlike every
                   #                      other timer here it is NOT the
                   #                      only thing enforcing its
                   #                      deadline: a restart mid-link
                   #                      loses the timer, and a stale
                   #                      pending row would then hijack
                   #                      every later plain DM from that
                   #                      player, so services/mal_link.py's
                   #                      get_pending_link applies the
                   #                      same MAL_LINK_EXPIRY_DELAY on
                   #                      read (and deletes what it finds
                   #                      expired). This job is cleanup,
                   #                      not the guarantee
    post.py       # Post: one announcement as it will be sent (text, card,
                   # dm_to for a player's DM instead of the topic, rich for
                   # a rich message right after it), and send_one: the card
                   # or text, then the rich message via send_rich
    moments.py    # posts a moment card (CharmMoment: whose art, who, title,
                   # caption) to the game topic with the plain line as the
                   # caption; a failed avatar/render/send falls back to the
                   # caption as text. Used by /guess (a forgiven miss) and
                   # the clue shop (a token-paid clue); DuelMoment for a hex
                   # cast or block; OmikujiMoment for the /omikuji card
                   # (drawn once: draw_omikuji_card, post_omikuji_card)
    season_posts.py  # turns the season pass rows (SEASON_TIER DMs,
                   # SEASON_COMPLETE topic line) into Posts
    goal_posts.py  # the four 100 Candles posts (RENDERERS: GOAL_MILESTONE,
                   # GOAL_REACHED, GOAL_BOSS as counter card/boss picture
                   # in the topic, BONE_FOUND as a DM) into Posts
    announcements.py  # the announcement outbox drain: a repeating 20s
                   # job, id order, nothing during quiet hours (rows wait),
                   # cards with the text as caption, albums for 3-10 rows
                   # of one event (chunked at 10, rendered bytes reused),
                   # avatars cached per drain, one drain at a time (the
                   # boss start awaits `drain` too), a drain stops at the first
                   # failed send, a row is given up after 3 attempts
                   # (season_teaser/start/end render a banner card, and
                   # teaser/start add the season guide as Post.rich; a
                   # cancelled season's rows are dropped unsent). A Post
                   # may be a DM (`dm_to`, the season pass notices): a DM
                   # the bot can't send (the player never started it, or
                   # blocked it) is given up with a WARNING, so it never
                   # blocks the topic posts behind it
    periods.py    # the period boundary job: a one-shot run_once at the
                   # next boundary that closes what ended (catching up
                   # after downtime) and re-arms itself; the first start
                   # only arms the running periods
    seasons.py    # the season boundary job: the same one-shot run_once
                   # shape as periods.py, at the next start/end, calling
                   # services/seasons/lifecycle.advance (which also
                   # catches up after downtime) and re-arming; with nothing
                   # on the clock it re-runs hourly, which also finalizes a
                   # closing season whose last game /stop deleted
    avatars.py    # a player's current profile photo (None on any miss ->
                   # the card draws initials)
    reveal.py     # Telegram side of the animated reveal (#295): the
                   # fire-and-forget pre-render at game start
                   # (start_pregeneration), render_reveal at the ending,
                   # reload_on_startup from the DB slot, finished(); falls
                   # back to the photo on any failure. Re-exports
                   # reveal_worker's names
    reveal_worker.py  # the one-worker spawn ProcessPoolExecutor
                   # (start_worker also warms it up, stop_worker
                   # terminates it, submit() replaces a dead pool) and
                   # RevealCache, the one-entry in-memory copy of the
                   # pre-rendered part
  services/       # the actual game logic — framework-agnostic, no
                   # python-telegram-bot imports in this package
    search/       # anime identification + screenshot fetching, called
                   # at setup time only, never per guess:
                   #   anilist.py    AniList GraphQL search (httpx) — no
                   #                 screenshot capability
                   #   shikimori.py  Shikimori GraphQL search + screenshots
                   #                 (httpx) — the RU-friendly
                   #                 alternative to anilist.py. Migrated
                   #                 off REST (issue #104) to sidestep a
                   #                 REST-only malformed-data shape (issue
                   #                 #103)
                   #   tenrai.py     Tenrai (third-party MyAnimeList API)
                   #                 search + screenshots (httpx) — needs
                   #                 a proxied client, like tmdb.py below
                   #                 (see "Infrastructure" above)
                   #   tmdb.py       TMDB search + screenshots (httpx) —
                   #                 needs a proxied client + a Bearer
                   #                 token, unlike anilist.py/shikimori.py
                   #                 above (tenrai.py also needs the
                   #                 proxy, just no token — see
                   #                 "Infrastructure" above)
                   #   mal_user.py   MyAnimeList's OFFICIAL API (OAuth2 +
                   #                 PKCE token exchange/refresh, plus the
                   #                 authenticated player's own anime
                   #                 list) — NOT part of the shared
                   #                 Provider/SearchModule/ScreenshotModule
                   #                 machinery the four providers above
                   #                 register into: "MAL list" isn't a
                   #                 Provider, the same way "manual" isn't
                   #                 (see MECHANICS.md's "Linking a
                   #                 personal MyAnimeList account"). Still
                   #                 shares http_retry.py's retry plumbing
                   #                 with the four above
                   #   rest.py       the JSON-GET + by-id-or-404 plumbing
                   #                 shared by the two REST providers
                   #                 above (tenrai.py, tmdb.py — not
                   #                 anilist.py or shikimori.py, both
                   #                 GraphQL with neither a by-id URL nor
                   #                 404 semantics). Generic over the
                   #                 parsed type, so each module's
                   #                 get_by_id keeps its own concrete
                   #                 return type (issue #68)
                   #   graphql.py    the shared GraphQL-over-HTTP plumbing
                   #                 for the two GraphQL providers above
                   #                 (anilist.py, then shikimori.py once
                   #                 it migrated onto GraphQL, issue
                   #                 #104) — the POST/decode/error-array
                   #                 handling rest.py provides for its
                   #                 own two REST providers
                   #   parsing.py    the entry-level guards all four
                   #                 share: skip a result whose shape
                   #                 the provider's own _parse_* can't
                   #                 index, and validate the fields it
                   #                 hands back. Here rather than in
                   #                 rest.py because anilist.py and
                   #                 shikimori.py need them too and
                   #                 deliberately share none of the REST
                   #                 plumbing (issue #83)
                   #   http_retry.py the 429/Retry-After retry loop
                   #                 shared by all four
                   #   cache.py      short-TTL, in-process, keyed-by-
                   #                 client-identity cache wrapping all
                   #                 four providers' search()/
                   #                 get_by_id()/screenshots() calls —
                   #                 read-only performance caching,
                   #                 unrelated to this project's
                   #                 DB-derived-flow-state principle
                   #                 (issue #11 — see CLAUDE.md)
                   #   base.py       SearchModule/ScreenshotModule classes
                   #                 giving Provider.search_module/
                   #                 screenshot_module (models/enums.py)
                   #                 real static checking instead of bare
                   #                 types.ModuleType (issue #169). Each
                   #                 provider module above ends with
                   #                 `service = ScreenshotModule(sys.
                   #                 modules[__name__])` (or SearchModule
                   #                 for anilist.py) — one shared,
                   #                 generic delegator per provider,
                   #                 forwarding to that module's own free
                   #                 functions via attribute lookup on
                   #                 the live module object rather than
                   #                 holding logic itself, which keeps
                   #                 cache.py's client-must-be-first-arg
                   #                 contract and every existing
                   #                 monkeypatch.setattr(shikimori,
                   #                 ...)-style test intact. `__init__`
                   #                 also verifies at import time that
                   #                 the module actually has a callable
                   #                 search/get_by_id/screenshots — the
                   #                 one check `ty` itself can't make
                   #                 since self._module: ModuleType
    matching.py   # normalize + rapidfuzz-match a guess against a game's
                   # cached title/synonyms — pure function, fully
                   # deterministic, no network calls
    mascot.py     # Nani Pix in the corner of every game image (#461): the
                   # Pose per moment (stage_pose, ending_pose), where she
                   # goes (box: bottom-right, 16% wide), compositing her
                   # last (compose / add_to_png / add_to_jpeg; a failure
                   # leaves the image without her) and the still the reveal
                   # video overlays (still_png); poses from assets/mascot/;
                   # every drawing function takes an optional costume key
                   # (art from assets/mascot/costumes/<key>/<pose>.png; a
                   # missing file is logged once at ERROR, she is drawn plain)
    pixelate/     # Pillow downscale/upscale pipeline — given raw bytes,
                   # a target width and a PixelAlgorithm, no DB or
                   # PixelStage dependency; callers resolve the width via
                   # settings/stage_config.py and the algorithm off the
                   # game row first:
                   #   render.py      the shared Pillow primitives (the
                   #                  plain mosaic, and the rank mosaic
                   #                  median/mode need), plus the clue
                   #                  shop's tile_box (a tile's pixel
                   #                  rectangle on the 8x8 grid) and
                   #                  reveal_tiles (pastes the original's
                   #                  tiles over the pixelated image)
                   #   algorithms.py  PixelAlgorithm -> implementation
                   #                  registry, and pixelate() itself
                   #   fingerprint.py perceptual 64-bit difference hash
                   #                  and same_frame(): is this the same
                   #                  frame, resized/re-encoded or not
                   #                  (the screenshot clue, #446)
    reveal/       # the animated reveal video (#295): Pillow + ffmpeg
                   # subprocesses, no telegram imports; runs in the worker
                   # process (jobs/reveal_worker.py):
                   #   encode.py       the only module that runs ffmpeg and
                   #                   the fixed x264 contract both video
                   #                   parts share (part 1, TS remux, the
                   #                   ending, the stream-copy join)
                   #   effects/        one module per effect (iris,
                   #                   tile_flip, ripple, glitch, shatter;
                   #                   the Sakura spring_breeze and
                   #                   blossom_branch and the Yokai
                   #                   candle_snuff, night_parade and
                   #                   gashadokuro_rise, never
                   #                   random: store.RANDOM_EFFECTS;
                   #                   sakura_sprites.py draws the
                   #                   branch, blossom and leaf once)
                   #                   with shared helpers in _common.py;
                   #                   EFFECTS maps RevealEffect to them
                   #   celebration.py  the winner's badge, shine and
                   #                   confetti frames (reuses
                   #                   services/cards/render.py)
                   #   pipeline.py     the picklable worker entry points,
                   #                   pregenerate and finish, plus
                   #                   preview_clip (a whole reveal in one
                   #                   go for a cosmetic preview, leaving
                   #                   the static cache alone)
                   #   overlays.py     WIN_OVERLAYS: overlay key -> clip
                   #                   renderer for the ending
                   #                   (DEFAULT_OVERLAY = confetti)
                   #   petals.py       the Sakura win overlays: sakura
                   #                   petals over the badge (petal_drift,
                   #                   sakura_storm)
                   #   overlay_canvas.py the canvas every non-confetti
                   #                   overlay is drawn on: the clip area,
                   #                   fade in/out, edge_fade (a shape
                   #                   leaving the area dissolves) and the
                   #                   supersampled frame loop
                   #                   (render_layers/render)
                   #   spirits.py      the Halloween win overlays: bats
                   #                   bursting out of the badge (bat_burst),
                   #                   spirit flames orbiting above it, pasted
                   #                   from the 6 hitodama/f*.png sprite
                   #                   frames (hitodama)
                   #   bone_rattle.py  the Halloween bone_rattle win overlay:
                   #                   a skeleton dancing on the badge, jaw
                   #                   clacking, built from the skeleton/*.png
                   #                   sprites (skull, jaw, ribcage, pelvis,
                   #                   bone, hand, foot), bones rotated per
                   #                   segment from a seeded dance cycle
                   #   store.py        the single reveal_video slot: reserve,
                   #                   mark_ready/mark_failed (guarded by
                   #                   game_id), load, clear
    game/         # the state machine — the only package that mutates a
                   # Game row:
                   #   clock.py     deadline_after() — the single place every
                   #                game/turn deadline is computed from "now",
                   #                skipping quiet-hours time
                   #   state.py     create/advance/win/unsolved/timeout
                   #                transitions, plus display_title() and
                   #                SCREENSHOT_CAPABLE_PROVIDERS/
                   #                screenshot_capable_providers()
                   #   hard_mode.py the HARD MODE ruleset (2 turns, 2
                   #                screenshots/turn, fixed 1-guess-per-
                   #                turn budget, +2 win award) every
                   #                bot-autostarted game plays instead of
                   #                state.py's normal 5-PixelStage
                   #                progression — a related but distinct
                   #                concern, same relationship turns.py
                   #                already has to state.py. Imports
                   #                state.py at module level (reuses its
                   #                shared win/unsolved paths); state.py
                   #                imports this module back only via
                   #                local, function-body imports, to avoid
                   #                a genuine circular import — see
                   #                MECHANICS.md's "HARD MODE" section
                   #   guesses.py   the game_guesses log: log_guess and the
                   #                guessers() query the vote's candidates
                   #                come from
                   #   vote.py      the hard-mode vote (#252): opening it
                   #                (end_hard_mode_without_winner),
                   #                cast_vote, the unique-plurality rule
                   #                (decide_winner, VOTE_MIN_VOTES) and
                   #                close_vote; Telegram-free — see
                   #                MECHANICS.md's "HARD MODE vote"
                   #   history.py   /history's queries: finished (WON/
                   #                UNSOLVED) games newest first, all or
                   #                the ones a player played in, hosted
                   #                or won, and one game's record
                   #                (game_won/game_unsolved event facts,
                   #                the guess log, clue purchases with
                   #                their price, unrefunded bounty
                   #                contributions, stage_advanced events,
                   #                HARD MODE votes); maps the logged
                   #                unsolved cause and stage-advance
                   #                reason to player-facing enums
                   #   refinish.py  admin re-finish (#253): the
                   #                refusal rules and the UNSOLVED -> WON
                   #                transition /setwinner uses (turn left
                   #                where it is, ended_at kept)
                   #   turns.py     TurnState bookkeeping (who starts
                   #                next, their reminder/expiry timers,
                   #                and the 24h idle-autostart backstop) —
                   #                a related but distinct concern
                   #   autostart.py pure picking logic for a bot-initiated
                   #                game (no telegram/DB imports): rolls
                   #                the "overthrow" dice and gathers a
                   #                random anime + screenshot (Shikimori
                   #                random pick, Tenrai fallback), capped
                   #                retry loop, zero DB writes until a
                   #                full pick is in hand — see
                   #                jobs/timers/bot_claim.py, the
                   #                Telegram/DB-aware orchestration layer
                   #                on top of this
    quiet_hours.py  # pure quiet-window math (QuietHours, is_quiet,
                   # add_active_time, window_end_after, parsing) — no
                   # DB/Telegram; DST-correct via zoneinfo
    text.py       # cut_at_line: cut text to a length at a line break,
                   # with a marker (release notes, rich.py's fit)
    shapes.py     # pure vector shapes shared by the stage frames and the
                   # reveal overlays (the sakura petal outline, and
                   # bone_outline for bone_border and the skeleton art)
    easing.py     # smoothstep: the one clamped S-curve the reveal effects,
                   # overlays and season styles share
    stage_image.py # redraw_or_keep: runs the stage PNG through a frame,
                   # season style or haunted twist and, if the drawing raises,
                   # logs it and posts the stage as it was (frames.apply_frame,
                   # seasons/styles.apply_style and haunting.apply_twists use it)
    sprites.py    # the committed RGBA sprite loader (assets/sprites/):
                   # sprite, sprite_height (cached, scaled to a height),
                   # silhouette, and sprite_or_none/log_missing, the one
                   # "missing art is logged once per sprite" path (stdlib
                   # logging, since the reveal worker has no loguru setup);
                   # used by the Halloween stage styles, frames and reveal
                   # effects/overlays, which all render without art that is
                   # missing
    players.py    # Player lookup/creation, win-count bookkeeping,
                   # leaderboard query — everything that touches only
                   # the Player table (win increments themselves happen
                   # in services/game/state.py, alongside the Game row)
    mal_link.py   # the DB-facing half of personal MyAnimeList account
                   # linking — CRUD for mal_credentials/pending_mal_link
                   # (models/mal_link.py), encrypting access_token/
                   # refresh_token on write and decrypting on read via
                   # services/security/token_crypto.py, so no other
                   # module ever touches those two columns' raw
                   # ciphertext directly. Mirrors players.py's plain-
                   # session-parameter style — callers own the
                   # session_scope(...)/commit, these functions just
                   # mutate
    events.py     # the event log's write side: emit() appends an
                   # event_log row in the caller's transaction, then calls
                   # achievements.on_event
    achievements/ # the achievement engine, no Telegram — see
                   # "Achievements" below. definitions.py (what a
                   # Definition is + tier math), catalogue.py (all 33 plus the 17 season ones,
                   # in display order), ladders.py / conditions.py (pure
                   # progress functions over a History), history.py (the
                   # event_log-backed History), engine.py (on_event:
                   # grants, rewards, outbox rows), rewards.py (rarity ->
                   # 💠/points), titles.py, names.py (localized
                   # name/description), status.py (the view model behind
                   # /achievements, plus the top), periods.py (period
                   # math, scoring, freezing a closed period),
                   # season_eval.py (per-season achievements, Kind.SEASON:
                   # a SeasonHistory scoped to one season, period_key =
                   # run_id), season_progress.py (their progress
                   # functions), RunAchievement hooks for a run's own
                   # (seasons/definition.py, merged by catalogue.py),
                   # podium.py (a finished period as lines/a card),
                   # outbox.py (queue/list/settle)
    cards/        # Pillow image cards, no Telegram: render.py (unlock and
                   # podium cards), icons.py (the drawn diamond, trophy and
                   # star), backgrounds.py (optional per-slot anime
                   # backgrounds), profile_card.py (the /profile card:
                   # stamps, achievement chips, stats chips), glass.py (its
                   # default gradient and adaptive glass-pixel grid),
                   # season_card.py (the season teaser/start/end card),
                   # moments.py (Halloween moment cards for the game topic:
                   # charm_card, duel_card/blocked_duel_card; avatar in a
                   # glowing ring, item art, title and name pills on a
                   # generated background; JPEG out, no Telegram),
                   # goal_card.py (the 100 Candles counter card: the run's
                   # layered goal art, a rising Gashadokuro, a skull pile
                   # and ten candles, or boss.png alone; a missing file
                   # raises FileNotFoundError and callers fall back to text)
    economy/      # the currency economy (shown as 💠 pixels) — see MECHANICS.md's "Pixels".
                   # __init__.py deliberately re-exports nothing (import
                   # submodules directly): players.py imports
                   # config/wallet while earning.py imports
                   # services.game, which imports players, so an eager
                   # re-export would be an import cycle
                   #   config.py   EconomyKey, DEFAULT_AMOUNTS (the single
                   #               source of truth for amounts),
                   #               get_amounts/set_amount over the
                   #               currency_config override rows
                   #   wallet.py   the only code that moves currency:
                   #               transfer(session, Party, Party, amount,
                   #               LedgerEntry) adds one two-sided
                   #               CurrencyTransfer row and updates the cached
                   #               Player.currency; credit/debit are
                   #               house<->player wrappers; plus
                   #               balance/game_total/ledger_balance reads
                   #   rewards.py  pure reward math, no DB/Telegram
                   #   settlement.py  every money side effect of a game
                   #               ending unsolved (bounty refund + HARD MODE clue
                   #               cashback) or won by a vote/admin (settle_unsolved,
                   #               settle_disputed_win: win + compensation), so
                   #               the /guess, inactivity, timeout and
                   #               vote-close paths can't drift apart
                   #   messages.py earnings_suffix — renders an Earnings
                   #               value into the extra reply/caption lines
                   #   earning.py  applies rewards.py to real games:
                   #               award_guess/award_win/
                   #               award_prompt_start, called by the
                   #               /guess, /correct and DM-setup-confirm
                   #               handlers; returns an Earnings value
    clues/        # the clue shop's rules (#209), no Telegram — see MECHANICS.md's
                   # "Clue shop"
                   #   text.py   pure first/last letter and title-shape
                   #             (masked title) logic
                   #   shop.py   offers/price/purchase/refund/mark_shared:
                   #             what a player may buy, at what price, and
                   #             the charge (through economy/wallet.py) plus
                   #             CluePurchase bookkeeping; Refusal and
                   #             ShopRefusedError for the rejected cases
                   #   handouts.py  which screenshots the shop handed out
                   #             per game (#446): never sold twice in one
                   #             game, refund or not
                   #   author_list.py  the author's clue screenshot list
                   #             (#450): add/remove/reset, the 10-entry and
                   #             duplicate rules, handout keys, `unsold`
                   #             (shared by the shop's availability check
                   #             and the picker), the empty-list warning
                   #   discount.py  stacking of percentage clue discounts (HARD
                   #             MODE sale + the season's): apply
                   #   (economy/) bounty.py   the pot: contribute, pay_out,
                   #               refund_pot, refund_note; BOUNTY_MIN. The
                   #               pot is derived from currency_transfers
                   #               (`pot` party rows), never a column
                   #   (economy/) tips.py     /tip's transfer; TIP_MIN
                   #   (economy/) sharpen.py  /sharpen's rules (check,
                   #               price, sharpen)
    i18n.py       # simple dict/JSON t(key, lang, **kwargs) — see
                   # CLAUDE.md's "Language / i18n"
    release_notes.py  # load(lang): the hand-written notes in release_notes/
                   # as a list of Release (page 0 the current notes, then
                   # up to four previous releases split on `## ` headings)
    version.py    # installed_version() from the package metadata
    seasons/      # seasons without Telegram — see MECHANICS.md's "Seasons":
                   #   schedule.py   the season_schedule rules (one open
                   #                 season, a started run never again,
                   #                 date changes, early end, cancel),
                   #                 refusals as ScheduleRefusedError
                   #   lifecycle.py  scheduled -> active -> closing ->
                   #                 ended (advance, next_boundary,
                   #                 on_game_ended, podium); finalizing
                   #                 freezes the podium and queues the
                   #                 end post
                   #   xp.py         Season XP awards for tagged games
                   #                 (on_event) and standings
                   #   coins.py      Season Coins 🪙 for the same events,
                   #                 priced by the run's CoinTable
                   #   season_pass.py  the pass: reached/sync (auto-grant in
                   #                 tier order), describe, buy_premium
                   #   season_shop.py  the Season Shop: stock, buy (🪙 charge +
                   #                 SeasonShopPurchase), ShopRefusedError
                   #   modifiers.py  season_of / for_game: a game's season run
                   #                 and its rule modifiers (clue discount)
                   #   haunting.py   haunted rounds: the roll at activation
                   #                 (on_activation), the stored twist, a
                   #                 boss's stacked twists (BOSS_ORDER), the
                   #                 twist ops on a stage PNG (pipeline:
                   #                 pixelate -> twists -> style -> frame ->
                   #                 Nani; the reveal is never twisted) and
                   #                 the caption lines
                   #   event_day.py  the Night Parade window in the group's
                   #                 timezone, is_event_day, the start/sunrise
                   #                 posts (due_posts/enqueue_due, called from
                   #                 lifecycle.advance) and next_boundary
                   #   multipliers.py  haunted/event-day/boss factors on 🪙
                   #                 and XP awards (guessers only: a boss
                   #                 has no host, see Game.bot_hosted)
                   #   group_goal.py the 100 Candles goal: candles (finished
                   #                 games by weight), contributors,
                   #                 milestones, settle (the one-time
                   #                 payout, called from
                   #                 consumer._season_mechanics) and the
                   #                 boss: boss_due, mark_boss
                   #   bones.py      the Bone Collector set: count, and
                   #                 on_game_won (grant at the set size, the
                   #                 BONE_FOUND DM); ACTIVE/CLOSING only
                   #   styles.py     season visual styles on a stage image
                   #                 (style_for, apply_style); watercolor.py
                   #                 is the watercolor drawing; moonlit.py
                   #                 the moonlit grade plus its top-corner
                   #                 art (assets/sprites/moonlit/)
                   #   season_history.py  the History one season's objectives
                   #                 and season achievements read (its games
                   #                 + tips in its dates); season-owned events
                   #                 (item_gained/pass_completed/season_ended)
                   #                 are admitted by type, so readers filter
                   #                 them by data.season_id
                   #   pass_completion.py  a pass track finishing: stamps
                   #                 season_pass.free_completed_at, queues the
                   #                 topic line, emits pass_completed (first)
                   #   goals.py      progress toward and wording of a Goal
                   #   objectives.py check (complete + pay + DM), status
                   #   pass_view.py  the /seasonpass text and its tier lines
                   #   season_guide.py  the rich-message season guide under
                   #                 the teaser/start banners: every mechanic
                   #                 of the run, numbers from the run, links
                   #                 into the user's guide (GUIDE_URL)
                   #   omikuji.py    the daily draw: one slip per group-local
                   #                 day (omikuji_draws), weighted pick,
                   #                 🪙 + charm payout, a kyō's self-prank
                   #                 (or spared), slip_png
                   #   hexes.py      hexes: cast (🪙, cooldown, Omamori
                   #                 block), triggers (Kappa/Kitsune),
                   #                 expiry, the omikuji self-prank
                   #   hex_marks.py  which hex is on a player now, and the
                   #                 marks prank hexes draw (💀, faceless)
                   #   hex_targets.py  who a player may hex now, most
                   #                 active first (the /hex picker)
                   #   hex_art.py    the hex moment cards' art per kind
                   #   conversion.py leftover 🪙 -> 💠 at the season's end
                   #                 (called from lifecycle._finalize)
                   #   consumer.py   hooks the above into services/
                   #                 events.py::emit
                   #   when.py       date + time parsing in the admin's
                   #                 timezone
                   #   tags.py       fetches a MAL id's genres/themes
                   #                 (Tenrai first, Shikimori fallback;
                   #                 TagsUnavailableError when neither
                   #                 answers) over services/search/tags.py
                   #   gate.py       the Verdict (PASSED / OFF_THEME /
                   #                 UNIDENTIFIABLE / UNAVAILABLE) and
                   #                 active_gate
    cosmetics/    # season cosmetics without Telegram — see MECHANICS.md's
                   # "Cosmetics":
                   #   looks.py        per-slot look validation (problems),
                   #                   allowed reactions, banner_path,
                   #                   MAX_TITLE_ID_BYTES
                   #   inventory.py    owns/grant/equip/unequip/equipped and
                   #                   look(session, player, slot)
                   #   costume.py      Nani Pix's costume on a game's pictures
                   #                   (for_player, the core resolver; for_game,
                   #                   for_game_id, for_viewer,
                   #                   active_run, problems): the starter's
                   #                   equipped one, else the season's
                   #                   default, else plain; read live
                   #   flair.py        named(): a name plus its flair emoji
                   #   frames.py       FRAMES and apply_frame
                   #   paper_frames.py the Sakura paper frames, "paper" and
                   #                   "washi" (pink, unryū fibres, pressed
                   #                   petals): deckled edge, soft shadow;
                   #                   seeded
                   #   gold_frame.py   "gold_washi": metallic gold leaf,
                   #                   seigaiha emboss, sakura corners
                   #   night_frames.py "ofuda_strip": talisman strips with
                   #                   red seals and ink strokes, laid end
                   #                   to end; deckled edge, seeded
                   #                   "bone_border": ivory bones end to end on a
                   #                   night band, a bone end in each corner
                   #                   "cobweb": faint, corner-faded webs in three
                   #                   corners (Nani's stays clear), each from
                   #                   its own seed; a spider on one
                   #   lantern_frame.py "lantern_string": chochin lanterns (assets/
                   #                   sprites/chochin.png) on a sagging cord
                   #                   along the top, a faint warm glow each;
                   #                   a missing sprite leaves cord and glow
                   #   stage.py        stage_png: a stage image with the
                   #                   starter's frame
                   #   reveal_choice.py  effect_for: the starter's
                   #                   transition, else random
                   #   profile.py      build(): banner, title, stamps, counts;
                   #                   roster()/neighbour() for ◀ ▶
                   #   consumables.py  counts of consumables a player holds
                   #                   (clue tokens, Ofuda, Omamori):
                   #                   count/add/take/holdings
                   #   ofuda.py        arming an Ofuda for a round and spending
                   #                   it to forgive a miss (arm/forgive,
                   #                   ArmRefusal); see MECHANICS.md's "Ofuda
                   #                   and Omamori"
                   #   showcase.py     what the card shows: picks (≤6 stamps,
                   #                   ≤4 achievements, tick order), else the
                   #                   newest seasons / rarest achievements
                   #   previews.py     render + the item_previews cache
                   #   clue_token_icon.py  the clue token's golden-ticket picture
                   #   card_style.py   the translucent card and name pill the
                   #                   costume sheet and consumable card share
                   #   consumable_card.py  a consumable's preview card (art, name)
    settings/     # bot-wide configuration, two persistence shapes:
                   #   bot_settings.py  singleton row — language,
                   #                    games-enabled flag, autostart-
                   #                    enabled flag, quiet hours, the
                   #                    partial-match threshold (BotSettings)
                   #   stage_config.py  one row per PixelStage — target
                   #                    width + wrong-guess limit
                   #                    (StageConfig), admin-adjustable
                   #                    via commands/stageconfig.py
    security/     # narrowly-scoped crypto helpers, not a project-wide
                   # security layer:
                   #   token_crypto.py  Fernet symmetric encrypt/decrypt,
                   #                    scoped to MalCredentials'
                   #                    access_token/refresh_token
                   #                    columns only (models/mal_link.py)
                   #                    — a leaked MAL refresh token
                   #                    grants a renewable window onto a
                   #                    real player's personal account,
                   #                    unlike TMDB's plaintext-stored
                   #                    read-only catalog token. Keyed by
                   #                    the bot-wide
                   #                    MAL_TOKEN_ENCRYPTION_KEY env var
                   #                    (config.py); a wrong/rotated key
                   #                    raises rather than silently
                   #                    returning garbage — callers treat
                   #                    that the same as "never linked"
  seasons/        # season run definitions (pure data, not services):
                   # definition.py (SeasonRun, XpTable, Gate), registry.py
                   # (finds runs/<run_id>.py), lock.py + runs.lock (a
                   # sha256 per shipped run module; a test fails if one is
                   # edited — a repeat is a new module). runs/sakura_1.py
                   # is the first real run (Sakura Season): its items,
                   # 12-tier pass, shop, objectives, run achievements,
                   # gate and watercolor style. Its art (key visual,
                   # stamp.png, stamp_plus.png, banners/) is in
                   # assets/seasons/sakura_1/
                   # runs/yokai_1.py is the second (Yōkai Night, Halloween):
                   # the first run to use every optional mechanic (haunt,
                   # event day, group goal, hexes, omikuji, bone set), a
                   # moonlit style, a pumpkin costume, 12 tiers, 14 shop
                   # cosmetics and 13 run achievements. Its art is in
                   # assets/seasons/yokai_1/. A run's gate tags (and its
                   # event day's) must appear in
                   # tests/seasons/gate_snapshot.json, a frozen copy of the
                   # genre/theme ids and names, so a wrong id fails the
                   # run's tests before it is locked (yokai_1 added Horror
                   # 14, Supernatural 37, Mythology 6, Vampire 32, then
                   # Action 1, Adventure 2, Fantasy 10 in #489).
                   # A RunAchievement may be tiered (`tiers` thresholds,
                   # one `rarities` entry per tier, climbing like a ladder
                   # inside its season); a run lists at most
                   # MAX_RUN_ACHIEVEMENTS (16).
                   # mechanics.py: the optional per-run mechanics (Palette
                   # and emoji, Haunt, EventDay, GroupGoal, HexRule,
                   # OmikujiOutcome, BoneSet) as pure data, plus problems(),
                   # their validation (see MECHANICS.md's "Optional
                   # mechanics per run"); models/halloween.py holds their
                   # tables
  release_notes/  # player-facing release notes per language, shown by
                   # /version: release-notes-<lang>.md (the release being
                   # built) and previous-releases-<lang>.md (up to four
                   # shipped ones) — rules in docs/release-notes.md
  models/         # SQLAlchemy ORM models, one module per table
    base.py       # declarative base
    player.py     # Player
    game.py       # Game
    turn_state.py # TurnState (singleton row)
    bot_settings.py  # BotSettings (singleton row — language, games_enabled,
                   #               autostart_enabled)
    stage_config.py  # StageConfig (one row per PixelStage)
    currency_transfer.py  # CurrencyTransfer (append-only two-sided 💠 ledger)
    currency_config.py  # CurrencyConfig (admin overrides of currency amounts)
    clue_purchase.py  # CluePurchase (one clue a player bought in one game)
    clue_screenshot_handout.py  # ClueScreenshotHandout (a screenshot the
                   #               shop handed out in a game; #446)
    clue_author_screenshot.py  # ClueAuthorScreenshot (an entry of the
                   #               author's clue list; #450)
    game_guess.py  # GameGuess (one row per /guess: text, stage/turn,
                   #           correct, partial reveal — #251)
    reveal_video.py  # RevealVideo (the single pre-rendered reveal slot,
                   #               at most one row ever; #295)
    game_vote.py  # GameVote (one current vote per voter per game; no
                   #           updated_at column — a changed vote just
                   #           overwrites candidate_id)
    mal_link.py   # MalCredentials (one row per linked player, encrypted
                   #               token columns), PendingMalLink (one
                   #               row per live /linkmal attempt's PKCE
                   #               state) — see services/mal_link.py
    event_log.py  # EventLog (append-only domain events)
    achievement.py  # AchievementGrant, AchievementClaim
    announcement.py  # AnnouncementOutbox
    period.py     # PeriodResult, PeriodState
    season.py     # SeasonSchedule, SeasonXp, SeasonResult, SeasonBalance, SeasonPass
    cosmetics.py  # OwnedItem, EquippedItem, ItemPreview, Consumable
    enums.py      # GameStatus, PixelStage, SetupStep, PixelReason, and Provider — the
                   # latter also exposes pick_prefix/id_attr_name/
                   # screenshot_module/search_module as properties, the
                   # single source of truth for what used to be four
                   # hand-maintained Provider-keyed dicts (issue #114)
                   # Naming rule for the season pass enums: a security linter
                   # reads "pass"/"token" in names as secrets, so the code
                   # names differ from the stored values on purpose:
                   # ConsumableKind.CLUE_TICKET and RewardKind.CLUE_TICKET
                   # (value "clue_token"), ItemSource.TIER ("pass"),
                   # CurrencyReason.TIER_REWARD ("pass_reward") and
                   # .PREMIUM ("premium_pass"), OutboxKind.SEASON_TIER and
                   # .SEASON_COMPLETE ("season_pass_done")
                   # RewardKind.STAMP / STAMP_PLUS are the free track's gold
                   # ring and the premium track's Sakura+ art on the season
                   # stamp (services/cosmetics/profile.py reads the claimed
                   # tiers; services/cards/backgrounds.py::season_stamp
                   # loads the run's art)
assets/          # fonts/ (bundled Noto Sans, OFL), seasons/<run_id>/ (a run's key
                   # visual, stamps and banners) and backgrounds/
                   # <unlock/rarity | podium/period>/n.png, optional card
                   # backgrounds (prompts: docs/card-backgrounds.md),
                   # sample_screenshot.jpg (the season-neutral still frame
                   # and transition previews are drawn on; prompt in the
                   # same doc), example1/2 (/stageconfig's examples) and
                   # mascot/<pose>.png (Nani Pix's six poses, 384 px wide;
                   # the full-size art lives in the repo-root assets/mascot/)
                   # and sprites/ (Halloween art for the stage styles,
                   # frames and reveal effects, loaded by
                   # services/sprites.py: moonlit/ the two corners of the
                   # moonlit style, chochin.png the lantern frame's
                   # lantern, candle.png the candle_snuff candle, parade/
                   # the night_parade walkers, gashadokuro/hand.png the
                   # giant skeleton hand, skeleton/ the bone_rattle parts
                   # and hitodama/f0-f5.png the spirit flame frames)
                   # and mascot/costumes/<key>/<pose>.png (the same six
                   # poses per costume, 384 wide and at most 480 tall) and
                   # costume_sheet_background.jpg (the costume preview
                   # sheet's night background), item_card_background.jpg
                   # (the consumable preview card's background) and
                   # icons/{ofuda,omamori}.png (512 px RGBA art of the two
                   # Halloween charms, drawn on the consumable preview card)
                   # and moments/{charm,curse,omikuji}_background.jpg
                   # (1200x800 backgrounds of the moment cards); under
                   # seasons/yokai_1/goal/ the 100 Candles art
                   # (background, skulls_0-4, gashadokuro, candle_lit,
                   # candle_out and boss.png) drawn by goal_card.py
migrations/       # Alembic migrations
tests/            # mirrors src/ layout; tests/docs/ guards the user's guide
                   # (EN/RU page parity, every command in its command table)
scripts/          # one-off / operational scripts: qlty_smells_gate.py (pre-commit),
                   # gen_docs_stages.py and gen_docs_cards.py (the guide's
                   # pixelation-stage images and example achievement cards;
                   # gen_docs_cards.py draws each season run's cards from a
                   # `DocsRun` entry in DOCS_RUNS: registry id, file slug,
                   # profile title, run achievement and made-up dates, so a
                   # new run adds one entry, not new code)
docs/site/        # the user's guide (Astro Starlight, EN + RU), published to
                   # GitHub Pages by docs.yml together with mal-callback.html
Dockerfile, docker-compose.yml   # bot + mariadb, see "Infrastructure" above
mise.toml, mise.lock  # pinned machine tools (static ffmpeg, Node for docs/site) + their sha256s, for local dev, CI and the image
```

`Provider.screenshot_module`/`search_module` resolve to real
`services.search.*` module objects, but the import backing each one lives
*inside* the property getter, re-run on every access, instead of at
`enums.py`'s module level — `services/search/*.py` already imports
`Provider` from `models.enums` at its own top level, so a module-level
import back here would be a real two-hop cycle
(`models.enums` <-> `services.search.*`). Don't "simplify" this into a
top-level import; it was tried and the cycle is real.

The two properties' *declared return types* are a separate, `TYPE_CHECKING`-only
concern from the runtime import above: they're `services/search/base.py`'s
`SearchModule`/`ScreenshotModule` abstract base classes, not bare
`types.ModuleType` (issue #169) — a `TYPE_CHECKING`-gated import never
executes, so it doesn't create the runtime cycle the paragraph above is
about. The two properties now return each module's `service` adapter
instance rather than the module itself — see `base.py`'s own docstring for
why (cache.py's client-must-be-first-arg contract).

### Reveal video

Every ending that reveals the clear image posts an animated MP4 (the
pixelated image turning into the clear one, plus a winner celebration);
`MECHANICS.md`'s "The reveal video" has what players see. Rendering is
CPU-heavy, so it is split: most of it happens ahead of time, in a separate
worker process, while the game is played.

```mermaid
flowchart LR
    subgraph bot[Bot process]
        start[activation<br/>preview.py / autostart.py] -->|reserve slot, pending| db[(reveal_video<br/>single row)]
        start -->|start_pregeneration| pre[pregen task]
        pre -->|run_in_executor| W
        pre -->|ready + part1_ts| db
        pre --> cache[RevealCache<br/>one entry]
        ending[ending sites<br/>guess / correct / timeout /<br/>inactivity / stop / vote] --> reveal[post_reveal / post_reveal_pair]
        reveal --> cache
        reveal -->|finish| W
        reveal -->|sendVideo or fallback sendPhoto| tg[Telegram]
    end
    subgraph W[Worker process, 1 worker]
        pg[pipeline.pregenerate]
        fin[pipeline.finish]
    end
```

- **Two parts.** `pipeline.pregenerate` renders part 1 (the pixelated
  stages and the effect) as MPEG-TS right after activation. It also draws
  the win overlay clips ahead: the default confetti, plus every overlay a
  player has equipped (`reveal_choice.overlays_in_use`, read by
  `jobs/reveal_pregen.py`). A Sakura overlay costs ~0.5 s to draw, and
  drawing it then keeps that off the win. One equipped later is drawn at
  the win instead.
  `pipeline.finish` renders the ending (the clear image, with the
  celebration badge on a win) and joins it to part 1 by stream copy,
  which only works because `services/reveal/encode.py` is the one place
  that runs ffmpeg and fixes the x264 settings both parts share.
- **The worker process.** `jobs/reveal_worker.py` owns a
  `ProcessPoolExecutor(max_workers=1)` on a `spawn` context, so renders
  are serialized and never take the bot's GIL. `_post_init` creates it
  (`start_worker` also warms it up, so the first real job doesn't pay
  interpreter start-up) and `_post_shutdown` stops it. If it dies
  (`BrokenProcessPool`), the next submit builds a new one and that reveal
  falls back to the photo.
- **The `reveal_video` slot.** One row at most (`slot` is always 1): the
  effect, the hard-mode image choice, a `pending`/`ready`/`failed` status
  and part 1 as MPEG-TS bytes. It is the source of truth.
  `services/reveal/store.py` guards every write by `game_id`, so a render
  that finishes after a newer game took the slot can't overwrite it. After
  a confirmed send, the row is deleted. `game_id` is a plain column rather
  than a FK, because `/stop` deletes the game row before its reveal.
- **The cache.** `RevealCache` (in `bot_data["reveal_cache"]`) holds the
  same one entry in memory, plus the in-flight future; it is a speed copy
  only. A reveal takes the pregen from the cache, else waits up to 5 s for
  the future, else reads the DB row.
- **Restart.** `reveal.reload_on_startup` looks at the running game's own
  slot: `ready` goes back in the cache, `pending` is re-rendered. A running
  (`ACTIVE`) game without a usable slot — it started before the reveal
  existed, its render failed, or its reservation was lost — gets a fresh
  one (effect, and hard-mode image, picked then) and is pre-rendered, so
  its ending still animates (issue #313). A slot of any other game is
  stale and cleared. A `VOTING` game is never backfilled: its reveal was
  already posted when the vote opened.
- **Fallback.** Any failure (no pregen, timeout, worker or ffmpeg error,
  Telegram rejecting the video) posts the still photo as before; the image
  is cleared only after a confirmed send. `ffmpeg`/`ffprobe` are BtbN's
  static 7.1.1 build, pinned in `mise.toml` with each platform's sha256 in
  `mise.lock`. Local dev and CI install it with `mise install` in locked
  mode; the Dockerfile does the same in a builder stage and copies only the
  two static binaries into the final image. All three run the same binary,
  so frame counts can't drift between ffmpeg versions.

### Before adding something new

When a change introduces a genuinely new file, module, enum, or shared
concept — not just a function added to an existing, already-scoped file —
decide its placement explicitly before writing code, and update this
section with the decision, rather than dropping it into whichever file
happens to need it first.

## Data model

```mermaid
erDiagram
    PLAYERS ||--o{ GAMES : starts
    PLAYERS ||--o{ GAMES : wins
    PLAYERS ||--o| TURN_STATE : "is next starter"
    PLAYERS ||--o| MAL_CREDENTIALS : "has linked"
    PLAYERS ||--o| PENDING_MAL_LINK : "has pending link"
    PLAYERS ||--o{ CURRENCY_TRANSFERS : "sends"
    PLAYERS ||--o{ CURRENCY_TRANSFERS : "receives"
    PLAYERS ||--o{ CLUE_PURCHASES : buys
    GAMES ||--o{ CLUE_PURCHASES : "has"
    PLAYERS ||--o{ GAME_GUESSES : makes
    GAMES ||--o{ GAME_GUESSES : "has"
    PLAYERS ||--o{ GAME_VOTES : "casts"
    PLAYERS ||--o{ GAME_VOTES : "is voted for"
    GAMES ||--o{ GAME_VOTES : "has"
    CURRENCY_TRANSFERS ||--o| CLUE_PURCHASES : "pays for"
    CURRENCY_TRANSFERS |o--o| CURRENCY_TRANSFERS : reverses

    PLAYERS {
        bigint telegram_user_id PK
        string username
        int wins
        int currency
        string timezone
    }
    GAMES {
        int id PK
        bigint starter_id FK
        int anilist_id
        int shikimori_id
        int tenrai_id
        int tmdb_id
        string title_romaji
        string title_english
        string title_native
        string title_russian
        string source
        string screenshot_source
        string screenshot_picker_provider
        enum setup_step
        json synonyms
        blob original_image
        enum status
        enum current_stage
        int wrong_guess_count
        int total_guess_count
        bigint winner_id FK
        datetime created_at
        datetime scheduled_end_at
        datetime ended_at
        datetime setup_deadline
        datetime inactivity_nudge_at
        datetime inactivity_advance_at
        bool hard_mode
        int hard_mode_turn
        int hard_mode_clue_discount
        blob hard_mode_image_a
        blob hard_mode_image_b
        datetime turn_received_at
        json shown_screenshot_urls
        datetime vote_deadline_at
        int vote_message_id
    }
    TURN_STATE {
        int id PK
        bigint next_starter_id FK
        datetime reminder_at
        datetime expiry_at
        datetime turn_opened_at
        datetime autostart_deadline_at
        datetime turn_received_at
    }
    BOT_SETTINGS {
        int id PK
        string language
        bool games_enabled
        int pinned_message_id
        bool autostart_enabled
        time quiet_start
        time quiet_end
        string quiet_timezone
        int partial_match_min_letters
    }
    STAGE_CONFIG {
        enum stage PK
        int target_width
        int wrong_guess_limit
    }
    MAL_CREDENTIALS {
        bigint telegram_user_id PK, FK
        string access_token
        string refresh_token
        datetime expires_at
        string mal_username
        datetime linked_at
    }
    PENDING_MAL_LINK {
        bigint telegram_user_id PK, FK
        string state
        string code_verifier
        datetime created_at
    }
    CURRENCY_TRANSFERS {
        int id PK
        string from_type
        bigint from_player_id FK
        string to_type
        bigint to_player_id FK
        int amount
        string reason
        int game_id
        int reverses_id FK
        datetime created_at
    }
    CURRENCY_CONFIG {
        string key PK
        int value
    }
    CLUE_PURCHASES {
        int id PK
        int game_id FK
        bigint player_id FK
        string kind
        int tile_index
        string screenshot_url
        string telegram_file_id
        datetime shared_at
        int transfer_id FK
        datetime created_at
    }
    GAME_GUESSES {
        int id PK
        int game_id FK
        bigint player_id FK
        string text
        int stage
        bool correct
        string partial_reveal
        datetime created_at
    }
    GAME_VOTES {
        int id PK
        int game_id FK
        bigint voter_id FK
        bigint candidate_id FK
    }
```

| Table | Status | Purpose |
|---|---|---|
| `players` | v1 | Telegram user id, opportunistically-captured `username`, `wins` counter (feeds `/leaderboard`), `currency` (v7: the 💠 pixel balance, `NOT NULL` with `server_default="0"` because the table already had live rows; only `services/economy/wallet.py` changes it, always together with a `currency_transfers` row), and an optional IANA `timezone` (set via `/timezone`, used to interpret that admin's `/quiethours` times). |
| `games` | v1 | One row per round. `status` is `SETUP` (starter is picking/confirming the anime in DM) → `ACTIVE` (posted to the group, guessing open) → optionally `VOTING` (hard mode only: the round ran out with no correct guess but at least one guess, and the group is voting — see `MECHANICS.md`'s "HARD MODE vote") → `WON`/`UNSOLVED` (terminal). `vote_deadline_at` (nullable) is when the vote closes, the absolute deadline `jobs/timers/vote.py` re-arms from on every restart; `vote_message_id` (nullable) is the ballot message whose buttons are removed on close. `source` (`"anilist"`/`"shikimori"`/`"tenrai"`/`"tmdb"`/`"manual"`) records which identification method was used; `anilist_id`/`shikimori_id`/`tenrai_id`/`tmdb_id` are one nullable column per provider — at most one is ever set from identification, but a screenshot cross-search (see below) can also populate one of these even when that provider wasn't the identification source. `setup_step` (`PICKING_METHOD`/`PICKING_SCREENSHOT`/`AWAITING_PHOTO_CHANGE`/`AWAITING_SYNONYM`/`ASKING_NUMBERS`/`PICKING_ALIASES`/`CONFIRMING`) tracks exactly where in the multi-step DM setup flow the starter is — only meaningful while `status` is `SETUP`, and (like everything else in that flow) derived from the DB rather than in-memory state, so a restart mid-edit resolves correctly. `pixel_algorithm` (`NEAREST`/`BOX`/`MEDIAN`/`MODE`/`LANCZOS`, defaulting to `MEDIAN`) is how each pixelation block's colour is chosen — picked by the starter from the confirmation preview, and stored per game rather than read from a shared setting because stages 2-5 are rendered much later and from elsewhere, so a mid-round change to a shared setting would make a round's later stages look unlike the ones already posted. `setup_deadline` (`created_at + 1h`) is when the setup-abandon timer fires if the row is still `SETUP` — see `MECHANICS.md`'s "Starting a game". `current_stage` tracks which pixelation level is currently shown (`STAGE_1`→`STAGE_2`→`STAGE_3`→`STAGE_4`→`STAGE_5`); `wrong_guess_count` resets to 0 each time the stage advances, while `total_guess_count` never resets (gates `/correct` on at least one real attempt). `inactivity_nudge_at`/`inactivity_advance_at` are the absolute deadlines for the 3h-nudge/6h-auto-advance inactivity clock, reset on every `/guess` — see `MECHANICS.md`'s "Inactivity" section. `original_image` holds the current game's screenshot as raw bytes directly, rather than a Telegram file_id — deferred-loaded (SQLAlchemy `deferred()`) so routine queries (status checks, the `/guess` hot path) don't pull a multi-hundred-KB blob every time; cleared once the reveal message (win or unsolved) is confirmed sent — see `MECHANICS.md`'s "Cleanup" note; nothing after a game ends needs to re-fetch the screenshot. `hard_mode`/`hard_mode_turn`/`hard_mode_image_a`/`hard_mode_image_b` are populated only for bot-autostarted games (see `MECHANICS.md`'s "HARD MODE" section) — `hard_mode` flags the row as one, `hard_mode_turn` is the 1-or-2 turn it's currently on (a plain nullable int, not a new enum: no admin config, no third value), and `hard_mode_image_a`/`_b` (both deferred-loaded like `original_image`) hold the one screenshot pair played across both turns. `hard_mode_clue_discount` (v9, `NOT NULL`, default 0) is the HARD MODE clue-shop discount in percent, fixed by `jobs/timers/bot_claim.py` from `hard_mode.next_clue_discount` (the streak of unsolved HARD MODE rounds) when the bot starts the round, so the number its first post announces never shifts; `0` for a normal game, and `services/clues/shop.py`'s `price` ignores it there. For these rows, `current_stage` and `original_image` stay `NULL` instead — a HARD MODE game never enters `state.py`'s normal PixelStage progression, so those columns have nothing to hold. `screenshot_source` and `screenshot_picker_provider` (both nullable, both `"shikimori"`/`"tenrai"`/`"tmdb"`) are two separate meanings that used to share one column, which is what let a genuine upload delete an identification provider id and let text typed at a same-provider gallery be read as a search query: `screenshot_source` is **image provenance** — which provider's `*_id` column is currently backing `original_image`, `null` for a genuine upload or no image yet, written only where the bytes themselves are (`commands/dm_start/screenshot_gallery.py`'s pick) — while `screenshot_picker_provider` is **picker state** — which provider the screenshot picker is currently *resolving* an anime for, i.e. which provider a typed DM message would be searched against, written by whichever screen the starter lands on, since only that screen knows whether anything is left to resolve: the screen a source-button *tap* lands on (the tap handler itself deliberately writes nothing — it does not yet know whether it will end on a gallery or a failure), any failure screen, and any gallery page that carries "Wrong anime? Search again" (every page past the first, and every cross-provider one) all set it, while a same-provider gallery and a finished pick clear it. A screen that draws that button without setting it is a bug — the button itself re-arms the column when *tapped*, but a typed correction has only the column to route on. Re-entering the picker from a later step (the "Search again" prompt reached from a stale gallery message after the preview went up) has to re-assert `setup_step` alongside it, or `search_text_handler` never reaches the branch that reads the column at all. `search_text_handler` routes on the picker column; the preview's "Change image" reads the provenance one. `turn_received_at` (v7, nullable) is the starter's `turn_state.turn_received_at` as of game creation — `null` if the turn was open to anyone; a game created within 1h of a non-null value earns the prompt-turn bonus (`services/economy/earning.py`). `shown_screenshot_urls` (v8, nullable JSON list) holds the screenshot URL(s) currently in play — the one a gallery pick or a bot autostart used, or both URLs of a HARD MODE pair; `null` for an uploaded photo — so the clue shop's extra-screenshot clue never offers one the group is already looking at. `numbers_matter` (nullable bool) is the creator's "numbers count" answer — `null` until asked or switched, read as false; when true, guess matching and the text clues keep this game's numbers (see `MECHANICS.md`'s "Guess matching"). `alias_suggestions` (nullable JSON, `[{"text", "selected"}]`) holds the extra names the background search (`commands/dm_start/aliases.py`) found on the other providers for the creator's checkbox step — `null` while it hasn't reported, `[]` once it found nothing or the creator is done; both are reset by `clear_identification`. Only one row may be `SETUP`/`ACTIVE`/`VOTING` at a time, enforced in `services/game/state.py`, not a DB constraint. |
| `turn_state` | v1 | Single row (`id=1`). `turn_received_at` (v7, nullable) is set when the turn is handed to a *different* specific player (a win, or `/skip @user`; re-designating the same player keeps the old value) and cleared (`null`) when the turn is opened to anyone, so an open turn earns no prompt bonus; unlike `turn_opened_at` it is not cleared at game start, because `create_setup_game` copies it onto `games.turn_received_at` for the prompt-turn currency bonus. `next_starter_id` is who's designated to start the next game; `null` means anyone can. Set to the winner on a `WON` game, changed by `/skip`, otherwise left alone (an `UNSOLVED` game doesn't force a turn on anyone). `reminder_at`/`expiry_at` are the win-turn 15min-reminder/12h-expiry absolute deadlines — set alongside `next_starter_id` whenever it becomes a real user, nulled when it's opened back up (see `MECHANICS.md`'s "Turn handoff"). `turn_opened_at`/`autostart_deadline_at` track the 24h idle-autostart backstop: `turn_opened_at` is when the turn most recently became open to anyone with no game running, `autostart_deadline_at` is `turn_opened_at + 24h`, the absolute deadline `jobs/timers/autostart.py`'s `schedule_idle_autostart()` re-arms from on every restart; both are `null` whenever a specific player is designated or a game is running — see `MECHANICS.md`'s "Bot-initiated games" section. |
| `bot_settings` | v2 | Single row (`id=1`). `language` (`"EN"`/`"RU"`) is the bot's current reply language, changed only via `/language` by a group admin/owner — see CLAUDE.md's "Language / i18n". `games_enabled` gates whether a new game may be *started*, changed via `/setgamesenabled` — see `MECHANICS.md`'s "Pixelation stages" section. `pinned_message_id` is the Telegram `message_id` of whatever "current image" is currently pinned in the game topic — a singleton pointer rather than a per-`games` column since the pin is meant to persist across games (the next game's first post naturally supersedes it); see `MECHANICS.md`'s "Pixelation stages" section. `autostart_enabled` (default `false`, opt-in) gates whether the bot may start a game itself — idle auto-start or "overthrow" — changed via `/setautostart`, checked in addition to (not instead of) `games_enabled`; see `MECHANICS.md`'s "Bot-initiated games" section. `quiet_start`/`quiet_end`/`quiet_timezone` (all `null` = off, the default) hold the quiet-hours window as local wall-clock times plus the IANA zone they were entered in, set via `/quiethours`; see `MECHANICS.md`'s "Quiet hours" section. `partial_match_min_letters` (v9, default 4) is how many letters a wrong guess's matched words must add up to before part of the title is revealed (`0` turns partial reveals off), changed via `/partialmatch`; see `MECHANICS.md`'s "Partial matches". |
| `stage_config` | v5 | One row per `PixelStage` (5 total, `stage` is the primary key). `target_width`/`wrong_guess_limit` are the admin-configurable pixelation width and wrong-guess allowance for that stage, seeded with defaults by migration and changed live via `/setstageconfig`/`/setstage` — see `services/settings/stage_config.py` and `MECHANICS.md`'s "Pixelation stages" section. |
| `mal_credentials` | v6 | One row per player who has linked a personal MyAnimeList account (`telegram_user_id` PK, FK to `players`) — see `MECHANICS.md`'s "Linking a personal MyAnimeList account". `access_token`/`refresh_token` are stored **encrypted** (Fernet, `services/security/token_crypto.py`), keyed by the bot-wide `MAL_TOKEN_ENCRYPTION_KEY` env var — `services/mal_link.py` is the only code that reads/writes these two columns directly, decrypting on read and encrypting on write; nothing else in the codebase touches the raw ciphertext. `expires_at` is when `access_token` needs refreshing, checked on demand right before a list fetch (`commands/dm_start/mal_browse.py`) rather than proactively. `mal_username` is reserved for a future display-name feature — no code path currently populates it (every write, initial link and re-link alike, passes `None`; nothing calls MAL's user-info endpoint), so it's always `null` today despite being nullable rather than dropped. `linked_at` is set once, on first link, and left alone on a re-link. |
| `pending_mal_link` | v6 | One row per player with a live `/linkmal` attempt in flight (`telegram_user_id` PK, FK to `players`) — the OAuth2 PKCE `state`/`code_verifier` pair generated when the authorize URL is built, persisted here (not `bot_data`/in-memory) so a bot restart mid-link doesn't silently lose it, matching this codebase's established setup-flow-state convention (issue #11). A second `/linkmal` while one is already pending overwrites this row in place (`services/mal_link.py`'s `upsert_pending_link`). `created_at` is the reference point for the 10-minute TTL, enforced in two places: the scheduled timer (`jobs/timers/mal_link_expiry.py`) that deletes an abandoned row, and — because that timer doesn't survive a restart — `services/mal_link.py`'s `get_pending_link`, which treats a row older than `MAL_LINK_EXPIRY_DELAY` as absent and deletes it. The read-side check isn't optional belt-and-braces: a surviving pending row makes `search_text_handler` route every later plain-text DM from that player into the code-paste branch, so a restart mid-link would otherwise silently eat their search queries, manual titles and synonyms forever. |
| `currency_transfers` | v7 | Append-only 💠 ledger: one row per movement, both sides explicit. `from_type`/`to_type` are a `CurrencyParty` (`house` = the game itself, where currency is created or spent; `player`; `pot` = a game's bounty escrow, phase 3) stored as plain strings; `from_player_id`/`to_player_id` (FKs to `players`) are set exactly for a `player` side. `amount` is always positive, `reason` a `CurrencyReason` stored as a plain string (`grant`, `wrong_guess`, `first_guess`, `win`, `setter`, `prompt_turn`, `clue_purchase`, `refund`, and, from phase 3, `bounty` for a pot contribution, `bounty_win` for the pot paid to the winner, `tip` and `sharpen`; later `cashback` for HARD MODE clue cashback and `compensation` for a vote/admin-decided win). A game's bounty pot is derived by summing its `pot` rows; there is no `games.bounty` column. Named CHECK constraints enforce the amount, that both party types are valid (`reason` deliberately has no CHECK: an open set that grows each phase), the player-id/type pairing, that a pot side has a `game_id`, and that the two sides differ. `game_id` is a plain integer with **no** FK, since `/stop` and setup-abandon delete `games` rows, the ledger must outlive them and a pot row must keep its game. `reverses_id` (self-FK, unique) names the row a refund undoes and blocks a double refund. `players.currency` is a cache of these rows (`wallet.ledger_balance` is the audit). The per-game wrong-guess cap is answered by summing these rows (the first-guess bonus uses `games.total_guess_count`), so no earnings state lives in memory. Written only via `services/economy/wallet.py`. |
| `currency_config` | v7 | Admin overrides of currency amounts (`key` PK, `value`), set via `/pixelconfig`. Only changed values have a row; defaults are constants in `services/economy/config.py`, so a new amount needs no seeding migration. The clue-shop prices (`clue_*` keys) live here too. |
| `clue_purchases` | v8 | One clue a player bought in one game (`kind` is a `ClueKind` stored as a plain string: first/last letter, title shape, screenshot, tile). `game_id` is a real FK with `ON DELETE CASCADE`, so a game deletion drops its purchases (the ledger rows stay); `/stop` refunds them first via `shop.refund_game`, and setup-abandon only deletes `SETUP` games, which cannot have any; `player_id` FKs `players`. `tile_index` (0-63, row-major on the 8x8 grid) is set for a tile (one per game: the first tile purchase's index, via `shop.round_tile`, is the round's tile and every later buyer's row repeats it; one tile per player) and `screenshot_url` for an extra screenshot, so *what* was bought lives here and never in the ledger. `telegram_file_id` is the delivered image's file_id, kept so sharing re-posts it without re-rendering; `shared_at` is set once when the player shares it with the group (free, once per clue). `transfer_id` (FK, unique) is the `currency_transfers` charge that paid for it; a failed delivery is refunded through a `reverses_id` ledger row and the purchase row is deleted. Written only via `services/clues/shop.py`. |
| `game_votes` | v9 | One current vote in a hard-mode vote (#252): `game_id` (real FK, `ON DELETE CASCADE`), `voter_id`, `candidate_id` (both FK `players`). Unique on (`game_id`, `voter_id`): changing a vote updates the row in place. Candidates are every player with a `game_guesses` row for the game, and nobody can vote for themselves (`services/game/vote.py`). |
| `game_guesses` | v9 | Every /guess: game, player, text, stage/turn, correct, partial reveal. `game_id` is a real FK with `ON DELETE CASCADE`, so it cascades with its game; `player_id` FKs `players`. `stage` is the PixelStage number (1-5) or the hard-mode turn (1-2); `text` is truncated to 255 characters. Written only via `services/game/guesses.py::log_guess`, from `state.record_guess` and `hard_mode.record_hard_mode_guess`. |
| `event_log` | v10 | Append-only domain events, the data source for achievements and deliberately not achievement-specific. `event_type` is an `EventType` stored as a plain string (a new type needs no migration), `actor_id`/`subject_id` are plain bigints (no FK) and `game_id` a plain int with **no** FK like `currency_transfers.game_id`, so rows outlive a `/stop`ped game. `data` is type-specific JSON. Indexed on `(event_type, actor_id)`, `(event_type, subject_id)`, `game_id` and `occurred_at`. It starts empty on deploy, which is the no-backfill rule. Written only through `services/events.py::emit`. Season Phase 5 adds three types: `item_gained` (a cosmetic granted, any source), `pass_completed` (a pass track finished; `premium`, and `first` for the first free completion in a season) and `season_ended` (one per ranked player when a season finalizes). `game_won` facts also carry `gate_tags`. The three season-owned types have no season game, so the season history scope admits them by type and readers filter on `data.season_id`. |
| `achievement_grants` | v10 | One achievement tier a player unlocked: `key`, `tier`, `rarity`, `reward`, `points`, the ledger `transfer_id` and `granted_at`. Unique on (`player_id`, `key`, `tier`, `period_key`). `period_key` is `NOT NULL DEFAULT ''` (`''` = not a period grant) because MariaDB treats NULLs as distinct in a unique index, which would let a champion tier be granted twice. |
| `achievement_claims` | v10 | The single holder of a group-unique tier (Pioneer, Milestone Keeper N). The primary key (`key`, `tier`) is what makes a second holder impossible. There is no timestamp: the grant row has it. |
| `announcement_outbox` | v10 | A post owed but not yet sent, to the group topic or (for a few kinds) a player's DM, written in the same transaction as what it announces. `kind` is an `OutboxKind` as a plain string: `unlock` and `period_summary` (achievements and champions); `season_teaser`, `season_start`, `season_end`, `season_tier`, `season_pass_done` and `season_objective` (seasons); `event_day_start`/`event_day_end` (the Halloween event day); `hex_notice` (a hex going off, or an omikuji self-prank); `goal_milestone`, `goal_reached` and `goal_boss` (the 100 Candles goal and its boss game); and `bone_found` (a Bone Collector find). `payload` is JSON. `batch_id` (the causing event) groups unlocks into one album, `attempts` counts failed sends (given up at 3), `posted_at` is NULL until delivered. Posted in id order by `jobs/announcements.py`. |
| `period_results` | v10 | One player's place on a closed period's podium (`period_type`, `period_key`, `rank`, `player_id`, `score`, `wins`), frozen when the period closed. `rank` is the competition rank, so tied players share it. Unique on (`period_type`, `period_key`, `player_id`). |
| `period_state` | v10 | One row per period type (`period_type` PK): `next_end`, the UTC end of the next period to close. Created at the first start with the running period, so nothing before the deploy is scored; a late start catches up from it. |
| `players` additions | v10 | `title_key` (the title chosen with `/title`) and `first_name` (kept current by `remember_user`, shown when there is no @username). |
| `games` addition | v10 | `activated_at`: when the game went live (`created_at` is when setup started), used by `win_facts.seconds` (activation to the game's end). |
| `reveal_video` | v11 | The one pre-rendered animated reveal (#295), at most one row: `slot` PK, always 1. `game_id` (plain column, no FK, because `/stop` deletes the game row before its reveal), `effect` (`RevealEffect`, picked at game start), `image_choice` (`a`/`b`, hard mode only), `status` (`pending`/`ready`/`failed`), `part1_ts` (deferred LONGBLOB, part 1 as MPEG-TS), `join_offset` (the `-output_ts_offset` the ending needs so its first frame lands 1/FPS after part 1's last), `created_at`, `ready_at`. Written only via `services/reveal/store.py`; see "Reveal video". |
| `season_schedule` | v12 | Every scheduling of a season run, kept as history (`run_id`, `start_at`/`end_at` UTC, `status` a `SeasonStatus` stored as a plain string: `scheduled` -> `active` -> `closing` -> `ended`, or `cancelled`; `created_by`, `created_at`, `started_at`, `ended_at`). `services/seasons/schedule.py` enforces what the DB doesn't: at most one row in `scheduled`/`active`/`closing`, and a run that ever reached `active` (`started_at` set) is never scheduled again; no open row means seasons are off. Moved only by `services/seasons/lifecycle.py` and the `/season` command. See `MECHANICS.md`'s "Seasons". |
| `season_xp` | v12 | Append-only Season XP: `season_id` (FK), `player_id` (FK), `amount`, `source` (an `XpSource` stored as a plain string: `win`, `host`, `first_guess`, or `objective` for a completed season objective), `game_id` (a plain integer with **no** FK, like `currency_transfers.game_id`, so rows outlive a `/stop`ped game; for an objective, the game whose event completed it), `created_at`. Standings are `SUM(amount)` per player (`services/seasons/xp.py::standings`). Written by `services/seasons/xp.py::pay` (game XP, for games tagged to a season) and `services/seasons/objectives.py` (objective XP). |
| `season_results` | v12 | A finished season's frozen podium: one row per player with XP (`season_id`, `player_id`, `rank` as a competition rank so ties share it, `xp`), unique on (`season_id`, `player_id`). Written once when the season finalizes (`lifecycle._finalize`), so the end post and any later view read the frozen result, not the live sum. |
| `games` season columns | v12 | `season_id` (nullable FK to `season_schedule`): the season that was active when the game was activated (`services/game/state.py::activate_game`), `NULL` outside seasons. A game keeps it when it ends after the season's `end_at`, and its XP still counts. `anime_tags` (nullable JSON list of `{kind, name, mal_id}`): the identified anime's MAL genres/themes, fetched only while a gated season is active and kept for the confirm-time re-check. |
| `currency_transfers` season columns | v12 | `currency` (`base` = the 💠 balance, `season` = 🪙, a `Currency` stored as a plain string, default `base`) and a nullable `season_id`: a 🪙 movement is tagged with its season. New `CurrencyReason`s: `season_win`, `season_host`, `season_first_guess`, `pass_reward`, `premium_pass`, `season_conversion`, and from Phase 4 `season_shop` (🪙 spent in the Season Shop) and `season_objective` (🪙 paid for a completed objective). |
| `season_balances` | v12 | A player's 🪙 balance in one season (`season_id`, `player_id`, `balance`): a cache of the `currency = season` ledger rows, written only via `wallet`. Emptied by the season-end conversion. |
| `season_pass` | v12 | A player's pass progress in one season: `free_claimed` / `premium_claimed` (counts, since tiers are granted in order) and `premium_transfer_id` (the 💠 charge that bought Premium, `NULL` = no Premium), plus `free_completed_at` (Phase 5: when the free track was fully granted, `NULL` until then; it is how the first player to finish is known, see `pass_completed`'s `first`). Written by `services/seasons/season_pass.py` and `services/seasons/pass_completion.py`. |
| `season_shop_purchases` | Phase 4 | One Season Shop purchase: `season_id`, `player_id`, `offer_key`, `transfer_id` (unique, the 🪙 charge) and `created_at`. A player's per-season count per offer enforces its limit. Written only by `services/seasons/season_shop.py`. |
| `season_objectives` | Phase 4 | A completed objective: primary key (`season_id`, `player_id`, `objective_key`) and `completed_at`, so it pays once. Written only by `services/seasons/objectives.py`. |
| `consumables` | v12 | `player_id`, `kind` (a `ConsumableKind`, stored `clue_token`) and `count`: the clue tokens a player holds. Written only by `services/cosmetics/consumables.py`. |
| `clue_screenshot_handouts` | #446 | One row per screenshot the clue shop handed out in a game: `game_id` (FK, `ON DELETE CASCADE`), `screenshot_url`, `fingerprint` (the frame's 64-bit perceptual hash from `services/pixelate/fingerprint.py`, signed to fit `BIGINT`; `NULL` for rows the migration backfilled from earlier purchases) and `created_at`, and `image` (the full-quality original for the clue album posted under the reveal; deferred, set to `NULL` after the reveal, the row stays). (`game_id`, `screenshot_url`) is unique by `handouts.sellable`'s check before the charge, not a DB constraint: a 1024-character utf8mb4 column exceeds InnoDB's plain unique-key length, and updates are processed one at a time. Written by `shop.purchase` alongside the `CluePurchase` and deliberately never deleted by a refund, so a screenshot goes out at most once per game, to anyone. The extra-screenshot picker excludes its URLs and skips any candidate whose fingerprint matches one of these or the round's own image(s). Written only via `services/clues/handouts.py`. |
| `clue_author_screenshots` | #450 | One screenshot of a game's author's clue list, built on the setup preview's clue panel: `game_id` (FK, `ON DELETE CASCADE`, indexed), `source` (a `Provider` as a plain string, Shikimori/TMDB, or `NULL` for an upload), `url` (`NULL` for an upload), `image` (the full-quality original, deferred, set to `NULL` after the reveal; the source of the clue's pixelation and of its handout row's copy), `fingerprint` (64-bit perceptual hash, signed) and `created_at`. At most 10 per game and no two of the same frame, enforced by `services/clues/author_list.py::add`, not by the DB. The shop sells from it by `games.clue_screenshot_mode`; an entry's handout key, written as `screenshot_url` on its `clue_purchases` and `clue_screenshot_handouts` rows, is its `url`, or `author:<id>` for an upload. Emptied by a re-identification during setup, deleted with the game. Written only via `services/clues/author_list.py`. |
| `games.clue_screenshot_mode` | #450 | `random` (default, also the server default, so older rows read as Random) / `author` / `both`: where the *Extra screenshot* clue gets its pictures (a `ClueScreenshotMode` as a plain string). Chosen on the preview's clue panel, frozen at Confirm; always `random` for autostart and HARD MODE games. `setup_step` also gains `AWAITING_CLUE_PHOTO`, the wait for the author's clue upload. |
| `clue_purchases` token columns | v12 | `token_used` (the clue was paid with a clue token) and `transfer_id` now nullable: a token purchase has no ledger charge. A failed token delivery gives the token back. |
| `owned_items` | v12 | A season cosmetic a player owns: `player_id` (FK), `item_id` (`<run_id>/<slot>.<name>`, resolved through `seasons/registry.py`), `source` (an `ItemSource` as a plain string: `admin`, `pass` for a pass reward, `shop` for a Season Shop purchase, `goal` for the 100 Candles reward every contributor gets, or `bones` for a completed bone set), `season_id` (nullable FK), `acquired_at`. Unique on (`player_id`, `item_id`). Written only by `services/cosmetics/inventory.py::grant`. |
| `equipped_items` | v12 | The item equipped per slot: primary key (`player_id`, `slot`; `slot` a `CosmeticSlot` as a plain string), `item_id`. One item per slot, so equipping replaces. |
| `item_previews` | v12 | The Telegram `file_id` of an item's rendered preview (`item_id` + `lang` PK, `kind` a `PreviewKind`, `photo` or `video` since text previews are never stored, `created_at`), so a preview is uploaded once per language. `item_id` holds `previews.cache_key`: the item id, or `<item id>@<player id>` for a win effect (drawn on its viewer); a banner (drawn on the viewer's live card) is never stored. Emptied by `d7a3f1c9b5e2` when the sample picture changed. |
| `players.title_key` item encoding | v12 | Besides an achievement title key, `title_key` may be `item:<item id>`, a season title item (`services/achievements/titles.py`). Title item ids are at most 56 bytes (`looks.problems`) so they fit `/title`'s callback data. |
| `profile_showcase` | v12 | What a player picked to show on their `/profile` card (#413): `player_id` + `kind` (`ShowcaseKind`: `stamp` or `achievement`) + `ref` PK (a season run id, or an `achievement_grants.id` as text) and `position` (tick order). At most 6 stamps and 4 achievements (`services/cosmetics/showcase.py`). A pick that no longer resolves is skipped. With no pick resolving, the card shows the newest seasons and rarest achievements. |
| `used_menus` | #479 | A menu message whose one action already ran: (`chat_id`, `message_id`) PK. `services/used_menus.py::claim` inserts it in the same transaction as the picker's action, so a second tap finds it claimed and does nothing, and a rolled-back action releases it. Never pruned. |
| `pass_votes` | #428 | One player's `/pass` vote in one round: `game_id` (FK, `ON DELETE CASCADE`), `player_id`, `stage` (the PixelStage number or hard-mode turn), unique per (game, player, stage), so a stage advance resets the tally without deleting rows. |
| `hexes` | Halloween P1 | One hex a player cast on another in a season: `season_id` (FK), `kind` (a `HexKind` as a plain string), `caster_id` and `target_id` (FKs to `players`), `cast_at`, `expires_at` (pranks only), `resolved_at`/`outcome` (set when it is spent or blocked) and `game_id` (FK, the game a kappa/kitsune triggered on). Indexed on (`target_id`, `resolved_at`) and (`caster_id`, `kind`, `cast_at`) for the target's open hexes and the caster's cooldown. Written by `commands/hexes/`. |
| `armed_ofuda` | Halloween P1 | An ofuda a player armed for one game: primary key (`player_id`, `game_id`), so at most one per player per game, and `armed_at`. Written by `services/cosmetics/ofuda.py::arm` (the shop's Arm button) and deleted when the Ofuda forgives a miss. |
| `omikuji_draws` | Halloween P1 | A player's omikuji draw: `season_id`, `player_id`, `local_date`, `outcome` (an `OmikujiKind` as a plain string) and `drawn_at`; unique on (`season_id`, `player_id`, `local_date`) so a day has one draw. Written only by `services/seasons/omikuji.py::draw`. |
| `games` Halloween columns | Halloween P1 | `haunt_twist` (nullable string, a `HauntTwist`: set when the game is haunted), `boss_game` and `event_day` (booleans, default false). All three are written from Phase 3 and Phase 6. |
| `players.hex_opt_out` | Halloween P1 | Boolean, default false: the player refuses hexes cast on them. Read by `commands/hexes/`. |

### New Year persistence

Migration `71e92c4abf06` adds `games.glitch_key`, `games.glitch_seed`, `games.season_companions` and six tables under `models/season_progress.py`. Activation records the glitch and equipped companions on the game. Settlement uses those fields even when a player changes equipment before the result.

| Record | Key and contents |
| --- | --- |
| `season_game_completions` | One row per schedule and game, with a unique ordinal per schedule, completion time and optional first-win time. |
| `season_game_participants` | One row per completion and credited player, with a host flag and optional companion key. |
| `season_claims` | One claim per schedule, kind and key for a once-only trigger. |
| `player_progress` | JSON per player, kind and key for state such as room layouts, companion equipment, bond and friendship. |
| `season_snapshots` | JSON per schedule, kind and key for frozen views such as the final clubroom and personal finale postcards. |
| `season_gifts` | One row per envelope, unique by schedule, source and source key, with the sender, recipient and recorded outcome. |

`services/events.py` invokes season dispatch before the ordinary event consumers. Dispatch validates the tag under the schedule lock, records the completion and participant receipts, and runs the feature handlers in the same transaction. The handlers queue Telegram deliveries in the outbox for its worker. Finalization freezes standings, grants closing rewards, converts coins and saves the clubroom and archive snapshots before setting the schedule to ended. See the [season integration contract](docs/season-integration.md) for handler and progress APIs.

### Achievements

Rules are in `MECHANICS.md`'s "Achievements"; this is how they run.

```mermaid
flowchart LR
    Hooks["Choke points\n(_record_win, log_guess,\nwallet.transfer, …)"] -->|emit| Log[("event_log")]
    Hooks --> Engine["achievements.on_event"]
    Engine -->|reads| Log
    Engine --> Grants[("achievement_grants")]
    Engine -->|wallet.credit ACHIEVEMENT| Ledger[("currency_transfers")]
    Engine --> Outbox[("announcement_outbox")]
    PeriodJob["period boundary job"] --> Engine
    Outbox --> Drain["outbox drain job"] --> Topic["Game topic"]
```

**Flow.** The function that already owns a state change calls
`events.emit(...)` inside its own transaction: the `event_log` row, any
grants, the 💠 reward and the outbox row all commit or roll back together.
`emit` then calls `achievements.on_event`, which re-evaluates only the
definitions triggered by that event type, for the players involved. Progress
is never stored: ladders and sets are computed from `event_log` at
evaluation time by pure functions over a `History`. For each newly crossed
tier the engine inserts the `achievement_grants` row (plus the
`achievement_claims` row for a group-unique one), credits the reward through
`wallet.credit(reason=CurrencyReason.ACHIEVEMENT)` and queues an
`announcement_outbox` row. It re-reads the tiers a player holds before each
grant, so a cascade (a reward that unlocks Pixel Magnate, which pays again)
terminates and never grants a tier twice. Reversals (refund, cashback, any
row with `reverses_id`) never trigger anything. The `jobs/announcements.py`
drain then posts the outbox rows after commit, in id order, and the period
boundary job (`jobs/periods.py`) feeds champions into the same engine and
outbox, so a podium and its champion's unlock keep their order.

**Event hooks.** `game_activated` (`state.activate_game`, which sets
`Game.activated_at`), `guess` (`guesses.log_guess`), `game_won`
(`state._record_win`, every win path including refinish, taking
`terms: WinTerms(award, how)`; `win_facts.seconds` runs from activation to
the game's end), `game_unsolved` (`state.force_unsolved`), `stage_advanced`,
`vote_counted`, `overthrown` (`autostart.maybe_overthrow`, the write is
guarded), `currency_moved` (`wallet.transfer`, so one hook covers every 💠
movement), `clue_purchased`/`clue_refunded` and `bounty_settled`.

**Delivery.** Outbox rows are posted at least once: a crash between the send
and `mark_posted` re-posts that row. A row that fails to render is marked
failed, a drain stops at the first failed send (so order holds) and a row is
given up after 3 attempts with an ERROR. Quiet hours make rows wait. The
drain is a repeating 20s job started in `_post_init`, so there is nothing to
re-arm per row.

**Periods.** `PeriodState.next_end` drives a one-shot boundary job that
closes every period that ended (oldest first, so downtime across several
boundaries, DST included, is caught up exactly once) and re-arms for the
next. The first start only arms the periods running at that moment.

**Rich messages.** `/achievements` and its browser use Bot API 10.3 rich
messages (`sendRichMessage`, `editMessageText` with a `rich_message`). PTB
22.8 speaks Bot API 10.0, so `commands/helpers/rich.py` sends them as raw
calls through `bot.do_api_request` until PTB supports them. On `BadRequest`
or `InvalidToken` it falls back to the same text sent plain (un-escaped),
with an ERROR, so a view never silently vanishes. Before sending, `fit()`
cuts a message over `RICH_LIMIT` (32768, the Bot API's rich-message text
limit, measured on the markdown source) at its last line break and
appends "…", also with an ERROR; the plain fallback is cut the same way
at `TEXT_LIMIT` (4096, sendMessage's limit). Otherwise the send is
rejected and the tap does nothing (#323). The rich-message cap of 500
blocks (table rows count) isn't guarded: /history's tables stay far
below it.

**Cards.** `services/cards/` draws the unlock and podium cards with Pillow,
using the bundled Noto Sans (Latin and Cyrillic, no emoji), a drawn diamond
for 💠, trophy for achievement points and star for the champion score, an
anti-aliased avatar badge (solid inner ring, a conic sweep-gradient outer
ring in a per-rarity palette, a glow), initials (letters only) when there is
no avatar, and an optional anime background per slot that is picked
deterministically by player and placed under a dark overlay. The profile card
adds colour PNG images from Noto Emoji (`assets/icons/`, 🏅 and 🎁 on
its stats chips), since the font has no emoji. It also adds achievement chips
(a rarity medal and the name on a translucent pill, at most four in two rows,
with smaller text for a long name so all four fit) and season stamps (the
run's stamp art in a ring, drawn supersampled, with the full name wrapped onto
two lines). Behind it all is the banner, unshaded, or a diagonal gradient,
with `glass.py`'s grid of faint glass pixels fading from the top-left corner
to the middle; each block reads the brightness under it and turns from white
glass over a dark picture to a faint dark tint with a two-tone bevel over a
light one. Every text on the card has a thin black outline instead. The
season card (`season_card.py`) shows the run's key visual unshaded under a
pink ribbon tag, the season name in a pink-to-gold gradient beside the run's
stamp tilted like a seal, and the dates with the 🗓 icon in a frosted pill.

**Testing.** Evaluating achievements on every emitted event would change
balances in the ~500 existing economy tests, so an autouse fixture in
`tests/conftest.py` switches evaluation off by default. A test or module
marked `@pytest.mark.achievements` (registered in `pyproject.toml`) switches
it back on.

## Game flow, topics, and commands

Full rules live in `MECHANICS.md`; this section is the interaction-model
summary.

- **Game setup** happens entirely in **1-to-1 DM** with the bot, via either
  of two entry points: send a photo directly, or send `/newgame` and pick
  a screenshot afterward instead (see `MECHANICS.md`'s "Starting a game"
  for the full walkthrough, including cross-provider screenshot
  resolution). Either way: pick AniList, Shikimori, Tenrai, TMDB, or manual
  entry, then either search and tap one of that service's results shown
  as an inline keyboard, or (for manual) type a title and at least one
  synonym directly — landing on a private preview once both a title and a
  screenshot exist — one album with the screenshot pixelated at all 5
  configured stages, captioned with the staged title/synonyms, followed
  by a separate message (`sendMediaGroup` can't carry a keyboard) with
  buttons to change the image, re-search, add a synonym, switch the
  pixelation algorithm (a submenu; picking one re-renders the album),
  or confirm and
  post to the group. Deliberately stateless across restarts: which game a
  DM is setting up comes from a DB lookup (`get_setup_game_for_starter`),
  which method was picked is stored on that row (`Game.source`) and
  which step of the flow the starter is on (`Game.setup_step`) rather
  than in memory, and a tapped result's title/synonyms are re-fetched
  fresh by the id embedded in the button's `callback_data`
  (`anilist.get_by_id`/`shikimori.get_by_id`/etc.) — none of it is cached
  in PTB's in-memory `user_data`, which a redeploy mid-setup would
  otherwise wipe.
- **Gameplay commands** such as `/guess`, `/correct` and `/skip` run in the configured game topic. `commands/helpers/scoping.py` checks both `GROUP_CHAT_ID` and `GAME_TOPIC_ID`.
- **`/stop`** is the odd one out: like game setup, it's DM-only (checked
  via `is_private_chat`, not the topic check above) so a stop/confirm
  exchange doesn't clutter the group topic — but unlike setup, its
  *outcome* is still announced back to `GAME_TOPIC_ID` once confirmed.
  See `MECHANICS.md`'s "Stopping a game" section.
- Guessing is via an explicit `/guess <text>` command rather than scanning
  every message, which also means the bot never needs Telegram's group
  privacy mode disabled — it only ever needs to see commands.

### New Year navigation

`commands/season_navigation.py` routes nine commands between the configured game topic and DM. `/clubroom` displays the shared scene directly in either place. The other eight commands return a DM link when used in the game topic. The router checks current group membership before opening a private command, link or navigation button. Buttons also check the viewer ID encoded when the menu opened.

`/room @username` and `/album @username` target another player's saved room or collection. The owner controls display changes. `/wrapped` opens only the requesting player's recap or postcard. Profile and inventory menus link to the same destinations through the shared router. See the [New Year route table](docs/newyear-navigation.md) for entry points, payloads and callbacks.

## Roadmap (explicitly out of scope for v1)

- **Multi-group / multi-topic support.** `GROUP_CHAT_ID`/`GAME_TOPIC_ID`
  are single env-var values; supporting more than one group is a real
  design change (per-chat config, per-chat active game), not a v1 concern.
- **Per-anime guess history / stats beyond win counts.** `players.wins` is
  the only aggregate tracked; anything richer (guess accuracy, fastest
  solve, per-anime stats) is a future addition, not blocked by anything in
  this schema.
- **Configurable stage thresholds/timeout per game.** Per-stage wrong-
  guess limits are admin-configurable globally (`services/settings/
  stage_config.py`, `/setstageconfig`/`/setstage`), but not *per game* —
  the 2-day-absolute-timeout and inactivity nudge/auto-advance delay
  constants are still fixed in `services/game/state.py`, and none of
  them are chosen by the starter.

## Testing strategy

- **Unit tests** (`tests/`, mirrors `src/` layout): `services/matching.py`
  gets fuzzy-match edge-case coverage (exact title, known synonym, typo
  within threshold, unrelated text); `services/pixelate/` gets
  output-dimension/block-size assertions per stage, run against every
  algorithm in the registry; `services/game/state.py`
  gets full state-machine coverage (win, stage-exhaustion → unsolved, timeout →
  unsolved, author override, skip/handoff, and the `original_image`
  cleanup after both terminal states) against `sqlite:///:memory:`.
  `commands/` tests are thin-layer — topic/DM scoping, error-to-reply
  mapping — not a second copy of the game-logic tests.
- **Manual end-to-end**: a throwaway test bot + empty test group (topics
  enabled, matching the real game topic) before anything touches the real
  group. See `README.md` for the deploy commands used there.
