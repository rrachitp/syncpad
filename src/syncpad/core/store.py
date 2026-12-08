"""Persistence: the change log and a snapshot of the materialised state in one SQLite file.

Every change (local or remote) is appended to the ``changes`` table as it is applied, so nothing is lost
if the app is killed. Loading replays the log; a snapshot of the notes (written on close and every few
thousand changes) makes that fast. The full log is kept because peers that were offline for a long time
still need the changes they missed.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from .rga import RGA
from .workspace import Change, Note, Workspace

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS changes(replica TEXT, seq INTEGER, body TEXT, PRIMARY KEY(replica, seq));
CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._since_snapshot = 0

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- small settings ----------------------------------------------------------------
    def get(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key: str, value: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, value))
            self._db.commit()

    # ---- loading -----------------------------------------------------------------------------
    def load(self, default_name: str = "This device") -> Workspace:
        replica = self.get("replica")
        ws = Workspace(replica, self.get("device_name", default_name) or default_name)
        if replica is None:
            self.put("replica", ws.replica)
        with self._lock:
            snap_row = self._db.execute("SELECT body FROM snapshot WHERE id = 1").fetchone()
            rows = self._db.execute("SELECT body FROM changes ORDER BY replica, seq").fetchall()
        changes = [Change.from_json(json.loads(r[0])) for r in rows]
        if snap_row:
            self._restore(ws, json.loads(snap_row[0]))
        # The full log is kept for serving peers; changes newer than the snapshot are applied.
        covered = dict(ws.vv)
        newer = []
        for ch in changes:
            if ch.seq <= covered.get(ch.replica, 0):
                ws.log.setdefault(ch.replica, []).append(ch)
            else:
                newer.append(ch)
        ws.receive(newer)
        return ws

    def _restore(self, ws: Workspace, data: dict) -> None:
        ws.vv = {k: int(v) for k, v in data["vv"].items()}
        ws.clock = int(data["clock"])
        for nid, nd in data["notes"].items():
            note = Note(nid, (int(nd["created"][0]), str(nd["created"][1])), RGA.from_snapshot(nd["text"]))
            note.meta = {k: (v[0], (int(v[1][0]), str(v[1][1]))) for k, v in nd["meta"].items()}
            note.updated_at = float(nd.get("updated", 0))
            note.authors = set(nd.get("authors", []))
            ws.notes[nid] = note
        ws.pending = [Change.from_json(c) for c in data.get("pending", [])]

    # ---- writing -----------------------------------------------------------------------------
    def attach(self, ws: Workspace, snapshot_every: int = 5000) -> None:
        """Persists every change applied to ``ws`` from now on."""

        def on_change(changes: list[Change], _remote: bool) -> None:
            with self._lock:
                self._db.executemany(
                    "INSERT OR IGNORE INTO changes VALUES(?, ?, ?)",
                    [(c.replica, c.seq, json.dumps(c.to_json(), separators=(",", ":"))) for c in changes],
                )
                self._db.commit()
                self._since_snapshot += len(changes)
            if self._since_snapshot >= snapshot_every:
                self.save_snapshot(ws)

        ws.subscribe(on_change)

    def save_snapshot(self, ws: Workspace) -> None:
        with ws.lock:
            data = {
                "vv": ws.vv,
                "clock": ws.clock,
                "notes": {
                    n.id: {
                        "created": list(n.created),
                        "meta": {k: [v[0], list(v[1])] for k, v in n.meta.items()},
                        "text": n.text.to_snapshot(),
                        "updated": n.updated_at,
                        "authors": sorted(n.authors),
                    }
                    for n in ws.notes.values()
                },
                "pending": [c.to_json() for c in ws.pending],
            }
        body = json.dumps(data, separators=(",", ":"))
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO snapshot VALUES(1, ?)", (body,))
            self._db.commit()
            self._since_snapshot = 0

    def size_bytes(self) -> int:
        p = Path(self.path)
        return sum(f.stat().st_size for f in (p, Path(self.path + "-wal")) if f.exists())
