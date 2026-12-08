import random

from syncpad.core.lab import benchmark, simulate
from syncpad.core.workspace import Change, Workspace


def sync_all(*wss):
    for a in wss:
        for b in wss:
            if a is not b:
                b.receive(a.changes_since(b.version_vector()))


def test_notes_meta_and_text_sync():
    a, b = Workspace("aaaa", "A"), Workspace("bbbb", "B")
    nid = a.create_note("hello", title="First")
    sync_all(a, b)
    assert b.notes[nid].text.text() == "hello"
    assert b.notes[nid].title == "First"
    a.edit(nid, 5, 0, " from A")
    b.edit(nid, 0, 0, "B says: ")
    a.set_meta(nid, "pinned", True)
    b.set_meta(nid, "title", "Shared")
    sync_all(a, b)
    assert a.notes[nid].text.text() == b.notes[nid].text.text() == "B says: hello from A"
    assert a.notes[nid].title == b.notes[nid].title == "Shared"
    assert a.notes[nid].get("pinned") and b.notes[nid].get("pinned")


def test_last_writer_wins_is_deterministic():
    a, b = Workspace("aaaa"), Workspace("bbbb")
    nid = a.create_note()
    sync_all(a, b)
    a.set_meta(nid, "title", "from a")
    b.set_meta(nid, "title", "from b")
    sync_all(a, b)
    assert a.notes[nid].title == b.notes[nid].title  # same winner everywhere


def test_out_of_order_and_duplicate_delivery():
    a, b = Workspace("aaaa"), Workspace("bbbb")
    nid = a.create_note()
    for k in range(30):
        a.edit(nid, len(a.notes[nid].text), 0, f"{k},")
    changes = a.all_changes()
    random.Random(3).shuffle(changes)
    b.receive(changes[:10] + changes[:5])
    assert b.pending  # waits for earlier changes
    b.receive(changes[10:] + changes)
    assert not b.pending
    assert b.notes[nid].text.text() == a.notes[nid].text.text()


def test_changes_since_only_sends_what_is_missing():
    a, b = Workspace("aaaa"), Workspace("bbbb")
    nid = a.create_note("x")
    sync_all(a, b)
    a.edit(nid, 1, 0, "y")
    missing = a.changes_since(b.version_vector())
    assert len(missing) == 1 and missing[0].body["s"] == "y"
    assert Change.from_json(missing[0].to_json()).to_json() == missing[0].to_json()


def test_trash_and_restore_and_history():
    a = Workspace("aaaa")
    nid = a.create_note("one")
    a.edit(nid, 3, 0, " two")
    a.set_meta(nid, "trashed", True)
    assert not a.visible_notes()
    a.set_meta(nid, "trashed", False)
    assert a.visible_notes()[0].id == nid
    hist = a.note_history(nid)
    assert a.text_at(nid, 0) == ""
    assert a.text_at(nid, 2) == "one"
    assert a.text_at(nid, len(hist)) == "one two"


def test_convergence_lab_many_trials():
    results = [simulate(replicas=4, ops=400, seed=s) for s in range(25)]
    assert all(r.converged for r in results)
    assert sum(r.duplicates for r in results) > 0
    assert max(max(r.divergence) for r in results) > 1  # replicas really did diverge before healing


def test_benchmark_reports_speeds():
    b = benchmark(2000)
    assert b["typing_ops_per_s"] > 1000 and b["merge_changes_per_s"] > 1000
