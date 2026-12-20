from sqlalchemy import select

from nani_pix_bot.models.enums import EventType, ItemSource, SeasonStatus
from nani_pix_bot.models.event_log import EventLog
from nani_pix_bot.models.season_progress import SeasonSnapshot
from nani_pix_bot.services.cosmetics import inventory, previews
from nani_pix_bot.services.seasons import gift_envelopes, progress


def test_progress_replacement_and_first_snapshot(session, active_season, tagged_game):
    content = {"layout": {"wall": "indigo"}}
    progress.save_progress(session, 1, "room", "winter", content)
    assert progress.snapshot(session, active_season.id, "clubroom", "80", content)
    content["layout"]["wall"] = "sunrise"
    assert not progress.snapshot(session, active_season.id, "clubroom", "80", content)
    progress.save_progress(session, 1, "room", "winter", content)
    stored = progress.get_progress(session, 1, "room", "winter")
    assert stored is not None
    assert stored.data == content
    assert session.get(SeasonSnapshot, (active_season.id, "clubroom", "80")).data == {
        "layout": {"wall": "indigo"},
    }


def test_historical_item_keeps_original_provenance(session, active_season, tagged_game):
    item_id = "demo_1/name_flair.blossom"
    request = inventory.ItemGrant(item_id, ItemSource.STORY, active_season.id)
    assert inventory.grant(session, 1, request)
    active_season.status = SeasonStatus.ENDED
    assert not inventory.grant(session, 1, inventory.ItemGrant(item_id, ItemSource.BOND))
    resolved = inventory.equip(session, 1, item_id)
    assert previews.render(resolved, "RU", previews.Viewer(1, "alice", "Alice")).text == "Alice 🌸"
    (event,) = session.scalars(select(EventLog).where(EventLog.event_type == EventType.ITEM_GAINED))
    assert event.data == {"item_id": item_id, "source": "story", "season_id": active_season.id}


def test_envelopes_keep_source_recipient_and_open_outcome(session, active_season, tagged_game):
    source = gift_envelopes.GiftSource(active_season.id, 2, "participation", "2/3")
    envelope = gift_envelopes.issue(session, source)
    assert gift_envelopes.issue(session, source).id == envelope.id
    second = gift_envelopes.GiftSource(active_season.id, 2, "participation", "2/7")
    assert gift_envelopes.issue(session, second).id != envelope.id
    assert gift_envelopes.send(session, envelope.id, 1, 2) is None
    assert gift_envelopes.send(session, envelope.id, 2, 2) is None
    active_season.status = SeasonStatus.ENDED
    sent = gift_envelopes.send(session, envelope.id, 2, 1)
    assert sent is not None
    assert sent.recipient_id == 1
    calls = []

    def award(db, season, gift):
        calls.append(gift.id)
        return {"item_id": "souvenir.7"}

    assert gift_envelopes.open_envelope(session, envelope.id, 2, award) is None
    for _ in range(2):
        opened = gift_envelopes.open_envelope(session, envelope.id, 1, award)
        assert opened is not None
        assert opened.item_id == "souvenir.7"
        assert opened.outcome == {"item_id": "souvenir.7"}
    assert calls == [envelope.id]
