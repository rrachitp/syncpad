import time

import pytest

from syncpad.core.crypto import AuthError, Channel, new_workspace_code, normalize_code
from syncpad.core.folder import FolderSync
from syncpad.core.net import SyncNode
from syncpad.core.session import Session
from syncpad.core.store import Store
from syncpad.core.workspace import Workspace


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_store_persists_and_snapshots(tmp_path):
    st = Store(tmp_path / "a.db")
    ws = st.load("A")
    st.attach(ws, snapshot_every=50)
    nid = ws.create_note("hello")
    for k in range(120):
        ws.edit(nid, len(ws.notes[nid].text), 0, str(k % 10))
    expected = ws.notes[nid].text.text()
    replica = ws.replica
    st.close()
    st2 = Store(tmp_path / "a.db")
    ws2 = st2.load()
    assert ws2.replica == replica
    assert ws2.notes[nid].text.text() == expected
    assert sum(len(v) for v in ws2.log.values()) == sum(len(v) for v in ws.log.values())
    ws2.edit(nid, 0, 0, ">")  # keeps numbering after reload
    assert ws2.vv[replica] == ws.vv[replica] + 1


def test_crypto_roundtrip_and_wrong_code():
    code = new_workspace_code()
    a = Channel(code)
    b = Channel(code.lower().replace("-", ""))
    assert a.tag == b.tag
    assert b.open(a.seal({"x": 1})) == {"x": 1}
    with pytest.raises(AuthError):
        Channel(new_workspace_code()).open(a.seal({"x": 1}))
    blob = bytearray(a.seal({"x": 1}))
    blob[-1] ^= 1
    with pytest.raises(AuthError):
        a.open(bytes(blob))
    with pytest.raises(ValueError):
        normalize_code("abc")


def test_tcp_sync_between_two_nodes():
    code = new_workspace_code()
    a, b = Workspace("aaaa", "A"), Workspace("bbbb", "B")
    nid = a.create_note("from a")
    na = SyncNode(a, Channel(code), discovery=False)
    nb = SyncNode(b, Channel(code), discovery=False)
    port = na.start()
    nb.start()
    try:
        nb.connect("127.0.0.1", port)
        assert wait_for(lambda: nid in b.notes and b.notes[nid].text.text() == "from a")
        b.edit(nid, 0, 0, "B: ")
        a.edit(nid, len(a.notes[nid].text), 0, " + A")
        assert wait_for(lambda: a.notes[nid].text.text() == b.notes[nid].text.text() == "B: from a + A")
        assert len(na.peer_list()) == 1 and na.peer_list()[0].name == "B"
    finally:
        na.stop()
        nb.stop()


def test_tcp_rejects_a_wrong_code():
    a, b = Workspace("aaaa"), Workspace("bbbb")
    a.create_note("secret")
    events = []
    na = SyncNode(a, Channel(new_workspace_code()), discovery=False, on_event=lambda k, t: events.append(k))
    nb = SyncNode(b, Channel(new_workspace_code()), discovery=False)
    port = na.start()
    nb.start()
    try:
        nb.connect("127.0.0.1", port)
        assert wait_for(lambda: "error" in events)
        assert not b.notes
    finally:
        na.stop()
        nb.stop()


def test_three_devices_in_a_chain_converge():
    code = new_workspace_code()
    ws = [Workspace(r, r.upper()) for r in ("aaaa", "bbbb", "cccc")]
    nodes = [SyncNode(w, Channel(code), discovery=False) for w in ws]
    ports = [n.start() for n in nodes]
    try:
        nodes[1].connect("127.0.0.1", ports[0])  # a - b
        nodes[2].connect("127.0.0.1", ports[1])  # b - c (a and c never talk directly)
        nid = ws[0].create_note("start")
        assert wait_for(lambda: nid in ws[2].notes)
        ws[2].edit(nid, 5, 0, " from c")
        assert wait_for(lambda: ws[0].notes[nid].text.text() == "start from c")
    finally:
        for n in nodes:
            n.stop()


def test_folder_sync_relays_between_devices(tmp_path):
    code = new_workspace_code()
    a, b = Workspace("aaaa"), Workspace("bbbb")
    fa = FolderSync(a, Channel(code), tmp_path)
    fb = FolderSync(b, Channel(code), tmp_path)
    nid = a.create_note("hello via folder")
    fa.sync_once()
    fb.sync_once()
    assert b.notes[nid].text.text() == "hello via folder"
    b.edit(nid, 0, 0, ">> ")
    fb.sync_once()
    fa.sync_once()
    assert a.notes[nid].text.text() == ">> hello via folder"
    # a third device joining later catches up from the files
    c = Workspace("cccc")
    FolderSync(c, Channel(code), tmp_path).sync_once()
    assert c.notes[nid].text.text() == ">> hello via folder"
    # files from another workspace live elsewhere and are never read
    other = FolderSync(Workspace("dddd"), Channel(new_workspace_code()), tmp_path)
    assert other.sync_once() == (0, 0)


def test_session_welcome_and_reopen(tmp_path):
    s = Session(tmp_path)
    assert len(s.ws.notes) == 1
    code = s.code
    s.close()
    s2 = Session(tmp_path, code)
    assert len(s2.ws.notes) == 1
    s2.close()
