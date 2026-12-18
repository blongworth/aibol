import aibol.plan.store
from aibol.events.normalize import Normalizer
from aibol.plan.store import PlanStore, changes
from aibol.sources.stations import StationTable


def make(tmp_path, text="id,station,event\na1,L1,CTD\na2,L5,IKMT\n"):
    plan = tmp_path / "events.csv"
    plan.write_text(text)
    return PlanStore(plan, StationTable.packaged(), Normalizer.from_yaml(), "UTC"), plan


def test_ids_kept_and_new_ones_unique(tmp_path):
    store, _ = make(tmp_path)
    rows = store.published()["rows"] + [{"station": "L6", "event": "CTD"}]
    ids = store.save_draft(rows, "Ann")["ids"]
    assert ids[:2] == ["a1", "a2"] and ids[2] not in ("a1", "a2")


def test_new_draft_gives_ids_to_published_file_keeping_edit_info(tmp_path):
    store, plan = make(tmp_path, "station,event\nL1,CTD\nL5,IKMT\n")
    store.save_draft(store.published()["rows"], "Ann")
    store.discard()
    rows = store.published()["rows"]
    assert all(r["id"] for r in rows)
    draft_ids = store.save_draft(rows, "Ann")["ids"]
    assert draft_ids == [r["id"] for r in rows]
    assert store.edit_info()["edited_by"] is None  # still "by hand": ids are not an edit


def test_duplicate_ids_are_errors(tmp_path):
    store, _ = make(tmp_path)
    rows = store.published()["rows"]
    rows[1]["id"] = "a1"
    assert "also used by row 1" in store.save_draft(rows, "Ann")["errors"][0]


def test_backups_pruned(tmp_path, monkeypatch):
    monkeypatch.setattr(aibol.plan.store, "MAX_BACKUPS", 3)
    store, plan = make(tmp_path)
    for i in range(5):
        rows = store.published()["rows"]
        rows[0]["notes"] = str(i)
        store.save_draft(rows, "Ann")
        store.publish("Ann")
    assert len(list((tmp_path / "backups").iterdir())) == 3
    assert store.edit_info()["edited_by"] == "Ann"


def test_changes_summary():
    a = [{"id": "1", "station": "L1", "event": "CTD"}, {"id": "2", "station": "L2", "event": "CTD"}]
    b = [
        {"id": "2", "station": "L2", "event": "Bongo"},
        {"id": "3", "station": "L3", "event": "CTD"},
    ]
    assert changes(a, b) == ["L2 Bongo: changed", "L3 CTD: added", "L1 CTD: removed"]
    assert changes(a, a[::-1]) == ["rows reordered"]


def test_tow_end_columns_round_trip(tmp_path):
    plan = tmp_path / "events.csv"
    plan.write_text("id,station,event\na1,L1.5,Stingray\n")
    store = PlanStore(plan, StationTable.packaged(), Normalizer.from_yaml(), "America/New_York")
    rows = store.published()["rows"]
    rows[0] |= {"end_station": "L4.5", "end_time": "2027-01-04T21:00"}
    saved = store.save_draft(rows, "Ann")
    assert saved["errors"] == []
    store.publish("Ann")
    text = plan.read_text()
    assert "end_station" in text and "L4.5" in text
    assert "2027-01-05T02:00Z" in text  # stored in UTC
    [row] = store.published()["rows"]
    assert row["end_station"] == "L4.5"
    assert row["end_time"] == "2027-01-04T21:00"  # shown in the display time zone
