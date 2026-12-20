# New Year release checklist

Operator rehearsal and release handoff for `newyear_1` (One More Episode! / Ещё одну серию!). See the [season guide](site/src/content/docs/seasons/one-more-episode.mdx), [New Year mechanics](../MECHANICS.md#new-year-marathon), and [integration contract](season-integration.md).

Use a disposable Compose project, an isolated MariaDB volume, synthetic accounts and rounds, and a staging bot/group where Telegram delivery needs to be observed. Run one polling process per staging bot identity. Keep the staging configuration and credentials separate from the release evidence. Record aggregates, fixture identifiers and redacted excerpts in the evidence bundle. All boxes below require evidence from the candidate being approved.

## Candidate, tools, and packaging

- [ ] Record the candidate SHA, previous release tag, candidate and baseline image IDs or digests, pinned tool versions, test data revision, and the guide build artifact. Attach the #494 acceptance matrix covering #495–#542 and reconcile any gaps against this SHA.
- [ ] Use the root mise configuration and locked dependencies. Set `NY27_BASELINE_REF` to the previous release tag and attach the run-lock diff. Verify that `newyear_1` matches its lock and that the previously shipped entries match their existing definitions.

```sh
git rev-parse HEAD
git diff "${NY27_BASELINE_REF:?}" HEAD -- src/nani_pix_bot/seasons/runs.lock
mise exec -- uv run --locked python -m nani_pix_bot.seasons.lock
mise exec -- uv run --locked pytest -q
mise exec -- uv run --locked pre-commit run --all-files
mise exec -- uv run --locked pytest -q tests/docs
```

- [ ] Capture CI-equivalent pytest and hook results for the same SHA, including Ruff, ty, vulture and the configured Qlty checks. Record skips explicitly. Run the existing story recovery, season replay and finale integration tests. Run each opt-in MariaDB case with its own empty disposable `ny27_test` schema using the documented `NY27_TEST_MARIADB_URL` fixture. These runs exercise startup migration, a legacy populated fixture, rollback, concurrency and archive replay.

```sh
mise exec -- uv run --locked pytest -q tests/seasons/test_story_recovery.py tests/seasons/test_newyear_replay.py tests/commands/test_finale_integration.py -k 'not mariadb'
mise exec -- uv run --locked pytest -q tests/models/test_season_progress_mariadb.py::test_migration_and_concurrent_completion_on_mariadb
mise exec -- uv run --locked pytest -q tests/commands/test_finale_integration.py::test_mariadb_replays_the_real_finale_after_restart
```

- [ ] From `docs/site`, install the locked site dependencies with `mise exec -- npm ci` and generate and build the guide with `mise exec -- npm run build`. Record the results, any Markdown and spelling review, and checks of EN/RU navigation, generated previews, mobile layout and release notes.
- [ ] Build and start the existing Compose services in the isolated candidate checkout. Compare `alembic current` with `alembic heads` after startup. Verify successful startup on both the fresh schema and the restored predecessor fixture.

```sh
docker compose -p ny27-candidate up -d --build
docker compose -p ny27-candidate ps
docker compose -p ny27-candidate logs --tail=100 bot
docker compose -p ny27-candidate exec -T bot uv run --no-dev alembic heads
docker compose -p ny27-candidate exec -T bot uv run --no-dev alembic current
docker compose -p ny27-candidate images bot
```

- [ ] Check the built image inventory against the acceptance matrix. Verify 36 album cards, nine episodes, six companion sets, 60 costume poses, 42 room layers, nine clubroom stages, and the shipped stamps, fortunes, frames, trophies, gifts and emblems. Confirm the runtime assets have documented license coverage. Check the image for source masters and review-only artwork, and record any retained collateral.
- [ ] Compare the candidate and previous release with the same synthetic workload and equivalent tooling. Record image size from `docker image inspect`, cold and warm render latency, peak memory, delivered Telegram media sizes, reveal cache hits and misses, and announcement counts. Compare both language paths and record a disposition for each material difference.

## Scheduling and rehearsal

Use `/season` from an administrator DM. `/timezone Europe/Moscow` sets the operator’s input zone. Check the group’s time zone and quiet window with `/quiethours`. The group zone controls January 1 and January 9 boundaries. Follow the [scheduling guide](site/src/content/docs/admins/seasons.mdx) and [quiet-hours guide](site/src/content/docs/admins/schedule.mdx).

- [ ] On staging, check eligibility, confirmation text, the exclusive end, and admin/member restrictions. Use `/season schedule newyear_1 <YYYY-MM-DD> <HH:MM> <YYYY-MM-DD> <HH:MM>` with staging dates. Verify `/season start <YYYY-MM-DD> <HH:MM>`, `/season end <YYYY-MM-DD> <HH:MM>` and `/season cancel` on a pending fixture. Use a fresh fixture if the run has already started there.
- [ ] Confirm the December 21, 2026 teaser at 09:00 and opening at 12:00 in Europe/Moscow. The season ends January 11, 2027 at 00:00 exclusive. Use the scheduling service’s optional `teaser_at` for delayed delivery. The regular `/season` command queues an immediate teaser.
- [ ] Rehearse the lifecycle from scheduled through active, closing and ended. Include a human-hosted round, a bot-hosted round, a timeout and a corrected late tagged round. Use `/setgamesenabled off` to pause new rounds while an existing round continues. `/season end now` requests an early end. Verify that a tagged round settles before standings, conversions and snapshots freeze.
- [ ] Attach the clock-driven replay results for natural counts 0, 10, 25, 40, 60, 80, 100, 125 and 150. Verify the opening announcement, January 1 gates, January 9 catch-up, and the contributor sets at 80 and 150. Check that catch-up grants shared story/cards without natural contributor rewards, that January 9–10 double draws use completion dates, and that replay/correction preserves the natural count and prior grants.
- [ ] Walk the EN and RU group and DM paths for teaser, opening, All-Nighter, chapter recap, album and the end announcement. Check representative player menus, permissions, stale buttons, missing media and callback lengths. Verify the All-Nighter rate follows activation across midnight and that quiet hours defer the expected announcements in order.

## Backup and compatible rollback

Take a pre-upgrade logical backup while the disposable bot and other writers are stopped. Use a protected MariaDB client option file inside each rehearsal `mariadb` container and verify that it connects through that container’s local socket. Set `NY27_DB_CLIENT_CNF` to that container path, `NY27_DB_NAME` to its disposable database name, and `NY27_REHEARSAL_DUMP` to a restricted file outside the checkout. Use the same backup recipe separately for the migrated compatibility fixture. See the [MariaDB dump guide](https://mariadb.com/docs/server/clients-and-utilities/backup-restore-and-import-clients/mariadb-dump) and [Compose exec reference](https://docs.docker.com/reference/cli/docker/compose/exec/).

From the predecessor rehearsal checkout, stop the bot before dumping.

```sh
(
  set -eu
  umask 077
  set -C
  docker compose -p ny27-predecessor stop bot
  docker compose -p ny27-predecessor exec -T mariadb \
    mariadb-dump --defaults-file="${NY27_DB_CLIENT_CNF:?}" \
    --single-transaction --quick --hex-blob --skip-add-drop-table \
    "${NY27_DB_NAME:?}" > "${NY27_REHEARSAL_DUMP:?}"
  test -s "${NY27_REHEARSAL_DUMP:?}"
)
```

Record the exit status, timestamp, checksum, MariaDB version, Alembic revision, image ID and aggregate fixture counts. Validate the dump by restoring it into an empty database. [MariaDB restore guide](https://mariadb.com/docs/server/mariadb-quickstart-guides/mariadb-restore-guide).

From a separate restore checkout with its own configuration and volume, start MariaDB.

```sh
docker compose -p ny27-restore up -d mariadb
docker compose -p ny27-restore ps mariadb
```

Once `mariadb` reports healthy and the target schema is empty, set the client option-file and database variables for this restore project. Keep the dump variable pointed at the verified backup.

```sh
docker compose -p ny27-restore exec -T mariadb \
  mariadb --defaults-file="${NY27_DB_CLIENT_CNF:?}" \
  "${NY27_DB_NAME:?}" < "${NY27_REHEARSAL_DUMP:?}"
```

- [ ] Boot the predecessor against the restored pre-upgrade schema and compare the saved revision, fixture aggregates, queued work and historical ownership. Upgrade a separate restored copy with the candidate and verify startup migration and rehydration of an in-flight game.
- [ ] Test an image-only rollback on a separate clone of the migrated schema. Approve it only if the predecessor’s normal startup recognizes that revision, and reads and writes the exercised fixtures correctly. A rejected Alembic revision, incompatible enum or failed smoke check selects the pre-upgrade restore path.
- [ ] Rehearse the fallback by starting the predecessor on a restored pre-upgrade backup in a fresh project. Record restore time and which later synthetic writes would be lost. Reconcile already delivered messages separately. Database restore leaves earlier Telegram deliveries visible. Keep the failed candidate volume and approved evidence available for investigation.

## Outbox recovery

Use a controlled staging delivery failure and restore delivery before the retry budget expires. Observe the queue before and after recovery. The worker polls in order, stops the current drain at the first failure and retries eligible rows. A row is eligible while `posted_at` is empty and `attempts` is below three. A restart uses the persisted queue. See [the drain job](../src/nani_pix_bot/jobs/announcements.py) and [outbox persistence](../src/nani_pix_bot/services/achievements/outbox.py).

```sql
SELECT kind, attempts, COUNT(*) AS posts
FROM announcement_outbox
WHERE posted_at IS NULL
GROUP BY kind, attempts
ORDER BY kind, attempts;
```

- [ ] Check quiet-hours deferral before treating pending rows as a delivery failure. Restore the staging delivery path and verify that the ordered queue drains. Restart the staging worker with `docker compose -p ny27-candidate restart bot` and verify pending recovery, chapter grouping and pass/achievement digest volume.
- [ ] Compare staged delivery records with committed receipts, grants and ledger entries. Investigate an exhausted row or ambiguous Telegram acknowledgement before any manual resend. Hold the handoff if delivery cannot be reconciled. The current drain leaves exhausted rows outside automatic retry.

## Post-close balances and frozen archive

- [ ] After the last tagged result, check the frozen standings and confirm one close and one balance conversion. Compare each synthetic participant’s conversion to `floor(coins / 2)`, including an odd balance and a one-coin balance. The debit empties the full seasonal balance. Compare the end announcement with ledger totals. Repeat the lifecycle check after restart and confirm that balances and podium results remain stable.
- [ ] For staging readback, set `@schedule_id` to the synthetic schedule ID in a read-only MariaDB session. The grouped conversion totals below expose duplicate debit or credit rows by comparing transfer and account counts. Compare Pixels credited against the sum of the floor of each debit divided by two.

```sql
SELECT COUNT(*) AS nonzero_balances
FROM season_balances
WHERE season_id = @schedule_id AND coins <> 0;

SELECT currency, COUNT(*) AS transfers, SUM(amount) AS amount,
       COUNT(DISTINCT CASE WHEN currency = 'season' THEN from_player_id
                           ELSE to_player_id END) AS accounts,
       SUM(CASE WHEN currency = 'season' THEN FLOOR(amount / 2) ELSE 0 END) AS expected_pixels
FROM currency_transfers
WHERE season_id = @schedule_id AND reason = 'season_conversion'
GROUP BY currency;
```

- [ ] Verify tied champions against the frozen standings and engravings against positive ties for early wins, distinct tip recipients and human-hosted games. Reopen an earned gift after close and verify the saved result and original-season rewards. Use an exhausted-pool fixture to check that closing and ended runs grant a numbered ornament. Recheck the frozen standings and zero seasonal balances.
- [ ] From the private `/wrapped` recap or season archive, open the player’s finale postcard and the archived story, album, trophies, friends and clubroom. Compare with the last eligible game, then change current equipment and verify that the archived layout, companion, trophy and postcard stay frozen. Retry private retrieval after a failed DM. Check that the group recap uses aggregate results and that private cards are inaccessible to other players.

## Launch gate

- [ ] Record pass, failure or disposition for every acceptance row on the exact candidate. Attach the bilingual checks, lock comparison, regression results, asset inventory, baseline comparison, and backup, restore and recovery evidence. Record operator and reviewer approval before leaving rehearsal.
- [ ] Match the approved candidate to the image and guide artifacts before handoff. The existing [Release workflow](../.github/workflows/release.yml) and [guide workflow](../.github/workflows/docs.yml) own publication. Operator scheduling and publication require separate approval.
