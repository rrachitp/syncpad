"""Measures the numbers quoted in the README. Run: python tools/bench.py"""
from __future__ import annotations

import json
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from syncpad.core.crypto import Channel, new_workspace_code  # noqa: E402
from syncpad.core.lab import benchmark, simulate  # noqa: E402
from syncpad.core.net import SyncNode  # noqa: E402
from syncpad.core.store import Store  # noqa: E402
from syncpad.core.workspace import Workspace  # noqa: E402


def lab(trials: int) -> dict:
    t0 = time.perf_counter()
    rs = [simulate(replicas=5, ops=2000, partition=0.3, duplicate=0.15, seed=s) for s in range(trials)]
    return {
        "trials": trials,
        "converged": sum(r.converged for r in rs),
        "edits": sum(r.ops for r in rs),
        "messages_delivered": sum(r.messages for r in rs),
        "duplicates": sum(r.duplicates for r in rs),
        "max_distinct_versions": max(max(r.divergence) for r in rs),
        "seconds": round(time.perf_counter() - t0, 1),
    }


def bursts(chars: int = 50_000) -> tuple[Workspace, str]:
    """Types `chars` characters the way the editor sends them: one change per 300 ms burst (1-12 chars)."""
    rng = random.Random(5)
    ws = Workspace("aaaa", "A")
    nid = ws.create_note()
    typed = 0
    while typed < chars:
        n = rng.randint(1, 12)
        at = len(ws.notes[nid].text) if rng.random() < 0.85 else rng.randint(0, len(ws.notes[nid].text))
        ws.edit(nid, at, 0, "".join(rng.choice("abcdefgh ") for _ in range(n)))
        typed += n
        if rng.random() < 0.1 and len(ws.notes[nid].text) > 5:
            i = rng.randrange(len(ws.notes[nid].text) - 3)
            ws.edit(nid, i, 2, "")
    return ws, nid


def tcp_sync(ws: Workspace, nid: str) -> dict:
    code = new_workspace_code()
    fresh = Workspace("bbbb", "B")
    a = SyncNode(ws, Channel(code), discovery=False)
    b = SyncNode(fresh, Channel(code), discovery=False)
    port = a.start()
    b.start()
    t0 = time.perf_counter()
    b.connect("127.0.0.1", port)
    target = ws.notes[nid].text.text()
    while not (nid in fresh.notes and fresh.notes[nid].text.text() == target):
        time.sleep(0.005)
    secs = time.perf_counter() - t0
    a.stop()
    b.stop()
    return {"changes": len(ws.all_changes()), "seconds": round(secs, 3)}


def load_times(ws: Workspace) -> dict:
    with tempfile.TemporaryDirectory() as d:
        st = Store(Path(d) / "w.db")
        st.load()
        st.attach(ws, snapshot_every=10**9)
        st._db.executemany("INSERT OR IGNORE INTO changes VALUES(?, ?, ?)",
                           [(c.replica, c.seq, json.dumps(c.to_json(), separators=(",", ":"))) for c in ws.all_changes()])
        st._db.commit()
        st.close()
        t0 = time.perf_counter()
        Store(Path(d) / "w.db").load()
        replay = time.perf_counter() - t0
        st = Store(Path(d) / "w.db")
        st.save_snapshot(ws)
        st.close()
        t0 = time.perf_counter()
        Store(Path(d) / "w.db").load()
        snap = time.perf_counter() - t0
        size = (Path(d) / "w.db").stat().st_size
    return {"replay_s": round(replay, 2), "snapshot_s": round(snap, 2), "file_bytes": size}


if __name__ == "__main__":
    out = {"lab": lab(int(sys.argv[1]) if len(sys.argv) > 1 else 100), "per_keystroke": benchmark(20_000)}
    ws, nid = bursts()
    log_bytes = sum(len(json.dumps(c.to_json(), separators=(",", ":"))) for c in ws.all_changes())
    out["bursts"] = {"chars_typed": 50_000, "changes": len(ws.all_changes()), "log_bytes_per_char": round(log_bytes / 50_000, 1),
                     "note_length": len(ws.notes[nid].text)}
    out["tcp_initial_sync"] = tcp_sync(ws, nid)
    out["load"] = load_times(ws)
    print(json.dumps(out, indent=2))
