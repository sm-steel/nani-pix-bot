"""Adapt committed season economy and inventory events to gallery progress."""

from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import CosmeticSlot, CurrencyReason, EventType, ItemSource
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons.mechanics import OmikujiKind
from nani_pix_bot.services.achievements import newyear, newyear_actions
from nani_pix_bot.services.achievements.newyear_catalogue import RUN_ID
from nani_pix_bot.services.achievements.newyear_progress import Evidence, PlayerEvidence
from nani_pix_bot.services.events import LoggedEvent

_COSMETICS = frozenset(
    {
        "win_effect",
        "host_transition",
        "host_frame",
        "name_flair",
        "guess_reaction",
        "profile_banner",
        "title",
        "mascot_costume",
        "pet_accessory",
        "pet_look",
    }
)
_CARD_PREFIX = f"{RUN_ID}/{CosmeticSlot.ALBUM_CARD.value}."
_CARD_IDS = {f"{_CARD_PREFIX}{number:02}": number for number in range(1, 37)}
_SETS = {group: set(range(group * 6 - 5, group * 6 + 1)) for group in range(1, 7)}
ActionEvidence = tuple[newyear.Action, PlayerEvidence]


def is_cosmetic(item_id: str | None) -> bool:
    """Whether an owned New Year item counts as a wearable or profile cosmetic."""
    run, _, key = (item_id or "").partition("/")
    return run == RUN_ID and key.partition(".")[0] in _COSMETICS


def album_sets(item_ids: Iterable[str]) -> set[int]:
    """Return all album set numbers represented by these owned item IDs."""
    return {(_CARD_IDS[item] - 1) // 6 + 1 for item in item_ids if item in _CARD_IDS}


def _album(session: Session, season_id: int, owner: int) -> Evidence:
    rows = session.scalars(
        select(OwnedItem.item_id).where(
            OwnedItem.player_id == owner,
            OwnedItem.season_id == season_id,
            OwnedItem.item_id.in_(_CARD_IDS),
        )
    )
    cards = {_CARD_IDS[item_id] for item_id in rows}
    personal = {number for number in cards if (number - 1) % 6 >= 3}
    sets = {group for group, members in _SETS.items() if members <= cards}
    return newyear_actions.album(cards, personal, sets, set())


def _item(session: Session, event: LoggedEvent) -> ActionEvidence | None:
    season_id, owner = event.data.get("season_id"), event.actor_id
    item = event.data.get("item_id")
    if not isinstance(season_id, int) or owner is None or not isinstance(item, str):
        return None
    if item in _CARD_IDS:
        return newyear.Action(season_id, "album", event.id), {
            owner: _album(session, season_id, owner)
        }
    if is_cosmetic(item):
        return newyear.Action(season_id, "item", event.id), {
            owner: newyear_actions.cosmetic_owned(item)
        }
    prefix = f"{RUN_ID}/room_furniture."
    if item.startswith(prefix) and event.data.get("source") == ItemSource.SHOP:
        owned = set(
            session.scalars(
                select(OwnedItem.item_id).where(
                    OwnedItem.player_id == owner,
                    OwnedItem.season_id == season_id,
                    OwnedItem.source == ItemSource.SHOP,
                    OwnedItem.item_id.startswith(prefix),
                )
            )
        )
        return newyear.Action(season_id, "item", event.id), {
            owner: newyear_actions.shop_furniture(owned)
        }
    return None


def _fortune(_session: Session, event: LoggedEvent) -> ActionEvidence | None:
    season_id, owner = event.data.get("season_id"), event.actor_id
    day = event.data.get("local_date")
    if not isinstance(season_id, int) or owner is None or not isinstance(day, str):
        return None
    facts = newyear_actions.fortune(
        date.fromisoformat(day), great_blessing=event.data.get("outcome") == OmikujiKind.DAIKICHI
    )
    return newyear.Action(season_id, "fortune", event.id), {owner: facts}


def _tip(session: Session, event: LoggedEvent) -> ActionEvidence | None:
    if event.data.get("reason") == CurrencyReason.TIP:
        return newyear.tip_action(session, event)
    return None


_ADAPTERS = {
    EventType.ITEM_GAINED: _item,
    EventType.OMIKUJI_DRAWN: _fortune,
    EventType.CURRENCY_MOVED: _tip,
}


def for_logged_event(session: Session, event: LoggedEvent) -> ActionEvidence | None:
    """Return New Year evidence for a supported persisted event."""
    adapter = _ADAPTERS.get(event.event_type)
    result = adapter(session, event) if adapter is not None else None
    if result is None:
        return None
    season = session.get(SeasonSchedule, result[0].season_id)
    return result if season is not None and season.run_id == RUN_ID else None
