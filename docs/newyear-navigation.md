# New Year navigation integration

This list covers the Telegram entry points and locale checks for the New Year run. See [handler groups](../ARCHITECTURE.md#handler-groups) for dispatch order.

| Destination | Feature entry point | Callback route or setup |
|---|---|---|
| `/marathon`, `/album` | `commands.marathon.season_entry`, `commands.album.season_entry` | `newyear_archive.archive_callback` handles `ny:` once through Marathon. `newyear_archive_links.open_deep_link` handles published archive links. |
| `/room`, `/clubroom` | `commands.room.season_entry`, `commands.clubroom.season_entry` | `rooms.install` initializes the stores and event consumer. Personal editor, visitor picker and clubroom routes are `r27:`, `r27p:` and `c27:`. |
| `/gifts`, `/trophies` | `gifts.open_menu`, `trophies.open_menu` | The shared registry adapts their `nyg:` and `nyt:` callbacks. Trophy display comes from `ny27_cabinet.displayed` with `TrophySlot.PROFILE`. |
| `/wrapped` | `wrapped.season_entry` | `finale_archive.archive_callback` handles `nyf:`. Archive collection buttons use the same registry as the profile and inventory. |
| `/companions`, `/friends` | `social.open_menu` | The shared registry adapts their single `ny-social:` callback. The profile label uses `ny27_social.display.active`. |
| New Year achievements | `achievements.newyear_gallery.open_gallery` | `ach_newyear` opens the gallery. `achievements.browser` handles its buttons. `services.achievements.catalogue` resolves the feature's `BY_KEY` definitions. |

- Keep `season_navigation.register` as the command registration for these nine commands and retain feature startup registration for event consumers. Include each callback pattern once.
- Keep the album, visuals, room, gift, trophy and social item providers in `seasons.registry`. The declared run catalog takes precedence for IDs it already supplies.
- Verify the story rewards `title.all_nighter`, `name_flair.popcorn`, `title.collector` and `mascot_costume.first_sunrise` resolve in the merged catalog. Verify finale postcard retrieval and its closing lifecycle when the Wrapped feature is integrated.
- Merge the feature locale entries under their original keys. Use the shared `commands.*` descriptions and keep a single `cosmetics.slot.pet_accessory` pair from core. Run the i18n and command table tests on the merged locales.
- Walk the destinations in EN and RU with owner, visitor and nonmember accounts. Verify archived state, expired buttons, long names, gift and card ownership, and hidden achievement details.
