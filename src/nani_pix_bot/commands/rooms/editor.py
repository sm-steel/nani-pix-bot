"""Owner-bound, message-bound drafts for /room."""

from dataclasses import dataclass, field, replace
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from nani_pix_bot.commands.helpers import paging
from nani_pix_bot.services import i18n
from nani_pix_bot.services.rooms.catalogue import FURNITURE, Slot
from nani_pix_bot.services.rooms.layout import DEFAULT_LAYOUT, EditError, change, family, reset
from nani_pix_bot.services.rooms.store import RoomView

PREFIX = "r27:"
_PAGE_SIZE = 8
_EDIT_SLOTS = tuple(slot for slot in Slot if slot != Slot.PET)


@dataclass(frozen=True)
class Editor:
    """One local preview tied to the owner's room message."""

    view: RoomView
    lang: str
    message_id: int = 0
    token: str = field(default_factory=lambda: token_urlsafe(8))
    draft: dict[Slot, str] | None = None
    slot: Slot | None = None
    page: int = 0

    def accepts(self, actor_id: int, chat_id: int, message_id: int, token: str) -> bool:
        """Only the current draft on its owner's DM message may advance."""
        return (
            self.view.room.owner_id == actor_id == chat_id
            and self.message_id == message_id
            and self.token == token
        )

    def replace(self, **kwargs) -> "Editor":
        """Move to a new view and invalidate buttons from the previous view."""
        return replace(self, token=token_urlsafe(8), **kwargs)

    def _options(self, slot: Slot) -> list[tuple[str | None, str]]:
        choices = {
            key: display.name
            for key, display in self.view.items.items()
            if family(display.slot) == family(slot)
        }
        if starter := DEFAULT_LAYOUT.get(slot):
            choices[starter] = i18n.t(f"room.item.{FURNITURE[starter].key}", self.lang)
        options: list[tuple[str | None, str]] = sorted(
            choices.items(), key=lambda row: (row[1].casefold(), row[0])
        )
        if slot not in DEFAULT_LAYOUT:
            options.insert(0, (None, i18n.t("room.remove", self.lang)))
        return options

    def _button(self, key: str, action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(i18n.t(key, self.lang), callback_data=self._callback(action))

    def _callback(self, action: str) -> str:
        return f"{PREFIX}{self.token}:{action}"

    def _choice_rows(self, slot: Slot) -> list[list[InlineKeyboardButton]]:
        start = self.page * _PAGE_SIZE
        options = self._options(slot)
        rows = [
            [InlineKeyboardButton(label, callback_data=self._callback(f"i{index}"))]
            for index, (_, label) in enumerate(options[start : start + _PAGE_SIZE], start)
        ]
        nav = paging.nav_row(
            lambda page: self._callback(f"p{page}"),
            self.page,
            paging.page_count(len(options), _PAGE_SIZE),
            self.lang,
        )
        if nav:
            rows.append(nav)
        rows.append([self._button("room.back", "back")])
        return rows

    def rows(self) -> list[list[InlineKeyboardButton]]:
        """Buttons that are valid for the current editor view."""
        if self.draft is None:
            return [[self._button("room.edit", "edit")]]
        if self.slot is not None:
            return self._choice_rows(self.slot)
        slots = [self._button(f"room.slot.{slot}", f"s{slot}") for slot in _EDIT_SLOTS]
        rows = [slots[start : start + 2] for start in range(0, len(slots), 2)]
        rows.append([self._button("room.reset", "reset"), self._button("room.cancel", "cancel")])
        if self.view.room.layout != self.draft:
            rows.append([self._button("room.save", "save")])
        return rows

    def allows(self, action: str) -> bool:
        """Check that the tap corresponds to a button in the current draft."""
        return any(
            button.callback_data == self._callback(action) for row in self.rows() for button in row
        )

    def preview(self, action: str) -> "Editor":
        """Apply one already-validated action without writing the room."""
        match action:
            case "edit":
                return self.replace(draft=dict(self.view.room.layout))
            case "reset":
                return self.replace(draft=reset())
            case "back":
                return self.replace(slot=None, page=0)
            case _:
                return self._preview_slot(action)

    def _preview_slot(self, action: str) -> "Editor":
        if action.startswith("s"):
            return self.replace(slot=Slot(action[1:]), page=0)
        if action.startswith("p"):
            return self.replace(page=int(action[1:]))
        if self.slot is None or self.draft is None:
            raise EditError("slot")
        key, _ = self._options(self.slot)[int(action[1:])]
        placements = change(self.draft, self.slot, key, self.view.bindings())
        return self.replace(draft=placements, slot=None, page=0)

    def caption(self, name: str) -> str:
        """Caption for the current saved view, preview or slot chooser."""
        if self.slot is not None:
            return i18n.t(
                "room.choose", self.lang, slot=i18n.t(f"room.slot.{self.slot}", self.lang)
            )
        return i18n.t(
            "room.preview" if self.draft is not None else "room.title", self.lang, player=name
        )

    def keyboard(self) -> InlineKeyboardMarkup:
        """Keyboard for an editor preview."""
        return InlineKeyboardMarkup(self.rows())
