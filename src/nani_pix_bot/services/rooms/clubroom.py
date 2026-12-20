"""Natural clubroom progression and replayable snapshots."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from typing import TypedDict

from nani_pix_bot.services import i18n

STAGES = (0, 10, 25, 40, 60, 80, 100, 125, 150)
FINALE_DAY = date(2027, 1, 1)
PETS_PER_PAGE = 8
TRUE_ENDING_PHOTO = "newyear_1/room_furniture.poster.framed_group_picture"
_TROPHIES = {
    80: "trophies/marathon_medal.png",
    150: "trophies/true_ending_crystal.png",
}


@dataclass(frozen=True)
class ParticipantPet:
    """The visible equipment of one participant, resolved to stable asset keys."""

    player_id: int
    pet_id: str
    asset_key: str
    accessory_key: str | None = None


@dataclass(frozen=True)
class ClubroomProgress:
    """Natural tagged completions and currently visible participant pets."""

    completed: int
    pets: tuple[ParticipantPet, ...] = ()


class _PetPayload(TypedDict):
    player_id: int
    pet_id: str
    asset_key: str
    accessory_key: str | None


class ClubroomPayload(TypedDict):
    """JSON fields written by core at finalization."""

    stage: int
    completed: int
    background_key: str
    trophy_keys: list[str]
    pets: list[_PetPayload]
    captions: dict[str, str]


@dataclass(frozen=True)
class ClubroomScene:
    """Resolved clubroom state. Archived scenes store both rendered captions."""

    stage: int
    completed: int
    background_key: str
    trophy_keys: tuple[str, ...]
    pets: tuple[ParticipantPet, ...]
    frozen_captions: tuple[str, str] | None = None

    @property
    def next_goal(self) -> int | None:
        """The next natural threshold on a live scene."""
        if self.frozen_captions is not None:
            return None
        return next((threshold for threshold in STAGES if threshold > self.stage), None)

    def page(self, index: int) -> tuple[ParticipantPet, ...]:
        """At most eight pets per page, in frozen lineup order."""
        start = max(0, index) * PETS_PER_PAGE
        return self.pets[start : start + PETS_PER_PAGE]

    def caption(self, lang: str) -> str:
        """Caption in the requested language, fixed once archived."""
        if self.frozen_captions is not None:
            return self.frozen_captions[int(lang.lower() == "ru")]
        caption = i18n.t(
            "clubroom.progress",
            lang,
            stage=i18n.t(f"clubroom.stage.{self.stage}", lang),
            count=self.completed,
        )
        if (goal := self.next_goal) is not None:
            key = "clubroom.january" if self.completed >= goal else "clubroom.next"
            caption += "\n" + i18n.t(key, lang, count=goal)
        return caption

    def freeze(self) -> "ClubroomScene":
        """Capture the exact scene and captions after all tagged games settle."""
        if self.frozen_captions is not None:
            return self
        captions = tuple(
            i18n.t(
                "clubroom.archived",
                lang,
                stage=i18n.t(f"clubroom.stage.{self.stage}", lang),
                count=self.completed,
            )
            for lang in ("en", "ru")
        )
        return replace(self, frozen_captions=(captions[0], captions[1]))

    def to_payload(self) -> ClubroomPayload:
        """Encode the frozen scene for persistence."""
        if self.frozen_captions is None:
            raise ValueError("clubroom scene is live")
        return {
            "stage": self.stage,
            "completed": self.completed,
            "background_key": self.background_key,
            "trophy_keys": list(self.trophy_keys),
            "pets": [
                {
                    "player_id": pet.player_id,
                    "pet_id": pet.pet_id,
                    "asset_key": pet.asset_key,
                    "accessory_key": pet.accessory_key,
                }
                for pet in self.pets
            ],
            "captions": {"en": self.frozen_captions[0], "ru": self.frozen_captions[1]},
        }

    @classmethod
    def from_payload(cls, payload: ClubroomPayload) -> "ClubroomScene":
        """Restore the saved scene without looking up current player equipment."""
        return cls(
            payload["stage"],
            payload["completed"],
            payload["background_key"],
            tuple(payload["trophy_keys"]),
            tuple(
                ParticipantPet(
                    pet["player_id"], pet["pet_id"], pet["asset_key"], pet["accessory_key"]
                )
                for pet in payload["pets"]
            ),
            (payload["captions"]["en"], payload["captions"]["ru"]),
        )


def clubroom_scene(progress: ClubroomProgress, local_date: date) -> ClubroomScene:
    """Select the natural stage with the January 1 gate applied."""
    cap = progress.completed if local_date >= FINALE_DAY else min(progress.completed, 60)
    stage = max(threshold for threshold in STAGES if threshold <= cap)
    return ClubroomScene(
        stage,
        progress.completed,
        f"clubroom/{stage}.webp",
        tuple(key for threshold, key in _TROPHIES.items() if stage >= threshold),
        tuple(sorted(progress.pets, key=lambda pet: pet.player_id)),
    )


def true_ending_grants(
    previous_stage: int, stage: int, crossing_contributors: Iterable[int]
) -> tuple[tuple[int, str], ...]:
    """The unique photo entitlements at the natural True Ending unlock."""
    if previous_stage >= 150 or stage < 150:
        return ()
    return tuple((player_id, TRUE_ENDING_PHOTO) for player_id in sorted(set(crossing_contributors)))
