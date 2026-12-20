# New Year navigation integration

The New Year menus use the [shared command routes](../ARCHITECTURE.md#new-year-navigation). `commands.season_navigation.register` installs the nine commands, the shared navigation callback, and each feature's callbacks once at application startup.

The shared DM links use `ny27_<destination>[_<target_id>]`. Private buttons use `ny27:<viewer_id>:<destination>[:<target_id>]` and belong to the viewer who opened the menu. `/start` also handles published story and album links (`ny_marathon`, `ny_e_<season_id>_<chapter>`, `ny_album`, and `ny_album_<username>`), the legacy `room_<username>` link, and the New Year achievement gallery (`ach_newyear`).

| Destination | Feature entry point | Callback route or setup |
| --- | --- | --- |
| `/marathon`, `/album` | `commands.marathon.season_entry`, `commands.album.season_entry` | `newyear_archive.archive_callback` handles `ny:` once through Marathon. `newyear_archive_links.open_deep_link` handles published archive links. |
| `/room`, `/clubroom` | `commands.room.season_entry`, `commands.clubroom.season_entry` | `commands.rooms.install` initializes the stores and event consumer. Personal editor, visitor picker and clubroom routes are `r27:`, `r27p:` and `c27:`. |
| `/gifts`, `/trophies` | `gifts.open_menu`, `trophies.open_menu` | The shared registry adapts their `nyg:` and `nyt:` callbacks. The profile reads its trophy pin through `ny27_cabinet.displayed` with `TrophySlot.PROFILE`. |
| `/wrapped` | `wrapped.season_entry` | `finale_archive.archive_callback` handles `nyf:`. Archive collection buttons use the same registry as the profile and inventory. |
| `/companions`, `/friends` | `social.open_menu` | The shared registry adapts their single `ny-social:` callback. The profile label uses `ny27_social.display.active`. |
| New Year achievements | `achievements.newyear_gallery.open_gallery` | `achievements.browser` dispatches the `ach:n:` gallery and `ach:y:` emblem sheet buttons. `services.achievements.catalogue` resolves the feature's definitions. |

The [season integration contract](season-integration.md) covers item IDs and the run catalog. The EN and RU locale files supply shared `commands.*` descriptions. The command table and locale tests check the published names and string keys, and the navigation tests cover DM links, account ownership and membership checks.
