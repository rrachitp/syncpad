"""A workspace of notes replicated through an append-only log of changes.

Each replica numbers its own changes 1, 2, 3, ... A *version vector* ``{replica: highest seq applied}``
summarises what a replica has seen, so two replicas can work out exactly which changes the other is
missing. Changes may arrive in any order and more than once: out-of-order ones wait in a pending list
until their dependencies (earlier changes of the same replica, the note they belong to, the characters
their inserts refer to) have been applied. That makes every replica converge to the same state.

Note text is an :class:`~syncpad.core.rga.RGA`; note metadata (title, tags, pinned, colour, trashed) are
last-writer-wins registers ordered by ``(lamport, replica)``.
"""
from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .rga import RGA, DeleteSet, InsertRun, diff_edit, op_from_json

META_KEYS = {"title", "tags", "pinned", "color", "trashed"}


@dataclass
class Change:
    replica: str
    seq: int
    lamport: int
    note: str
    body: dict
    at: float = field(default_factory=time.time)  # wall-clock time, only for display

    def to_json(self) -> dict:
        return {"r": self.replica, "q": self.seq, "l": self.lamport, "n": self.note, "b": self.body, "at": round(self.at, 3)}

    @classmethod
    def from_json(cls, d: dict) -> Change:
        return cls(str(d["r"]), int(d["q"]), int(d["l"]), str(d["n"]), dict(d["b"]), float(d.get("at", 0.0)))

    @property
    def last_lamport(self) -> int:
        """Highest Lamport value used by this change (insert runs use one per character)."""
        if self.body.get("t") == "ins":
            return max(self.lamport, int(self.body["c"]) + len(self.body["s"]) - 1)
        return self.lamport


@dataclass
class Note:
    id: str
    created: tuple[int, str]
    text: RGA = field(default_factory=RGA)
    meta: dict[str, tuple[object, tuple[int, str]]] = field(default_factory=dict)
    updated_at: float = 0.0
    authors: set[str] = field(default_factory=set)

    def get(self, key: str, default=None):
        v = self.meta.get(key)
        return default if v is None else v[0]

    @property
    def title(self) -> str:
        t = self.get("title", "") or ""
        if t:
            return str(t)
        first = self.text.text().strip().splitlines()
        return first[0][:60].lstrip("# ") if first else "Untitled"

    @property
    def trashed(self) -> bool:
        return bool(self.get("trashed", False))


def new_replica_id() -> str:
    return secrets.token_hex(4)


class Workspace:
    def __init__(self, replica: str | None = None, name: str = "This device"):
        self.replica = replica or new_replica_id()
        self.name = name
        self.notes: dict[str, Note] = {}
        self.vv: dict[str, int] = {}
        self.log: dict[str, list[Change]] = {}  # replica -> changes in seq order (index = seq - 1)
        self.pending: list[Change] = []
        self.names: dict[str, str] = {}  # device names learned from peers (display only)
        self.clock = 0
        self.lock = threading.RLock()
        self._listeners: list[Callable[[list[Change], bool], None]] = []

    # ---- listeners -------------------------------------------------------------------
    def subscribe(self, fn: Callable[[list[Change], bool], None]) -> None:
        """``fn(changes, remote)`` is called after changes are applied (from whatever thread applied them)."""
        self._listeners.append(fn)

    def _notify(self, changes: list[Change], remote: bool) -> None:
        if changes:
            for fn in list(self._listeners):
                fn(changes, remote)

    # ---- local changes ------------------------------------------------------------------
    def _emit(self, note: str, body: dict, lamport_width: int = 1) -> Change:
        seq = self.vv.get(self.replica, 0) + 1
        lamport = self.clock + 1
        ch = Change(self.replica, seq, lamport, note, body)
        self.clock = lamport + lamport_width - 1
        ok = self._apply(ch)
        assert ok, "a local change must always apply"
        self._record(ch)
        return ch

    def create_note(self, text: str = "", title: str = "") -> str:
        with self.lock:
            nid = secrets.token_hex(6)
            changes = [self._emit(nid, {"t": "note"})]
            if title:
                changes.append(self._emit(nid, {"t": "set", "k": "title", "v": title}))
            if text:
                changes.extend(self._edit(nid, 0, 0, text))
        self._notify(changes, False)
        return nid

    def set_meta(self, note: str, key: str, value) -> None:
        if key not in META_KEYS:
            raise KeyError(key)
        with self.lock:
            changes = [self._emit(note, {"t": "set", "k": key, "v": value})]
        self._notify(changes, False)

    def _edit(self, note: str, index: int, delete: int, insert: str) -> list[Change]:
        n = self.notes[note]
        out = []
        if delete > 0:
            ids = []
            for k in range(index, index + delete):
                ids.append(n.text.id_at(k))
            out.append(self._emit(note, DeleteSet(ids).to_json()))
        if insert:
            origin = n.text.id_at(index - 1)
            start = self.clock + 1
            run = InsertRun(start, self.replica, origin, insert)
            out.append(self._emit(note, run.to_json(), lamport_width=len(insert)))
        return out

    def edit(self, note: str, index: int, delete: int, insert: str) -> list[Change]:
        """Replaces ``delete`` characters at ``index`` with ``insert``."""
        with self.lock:
            changes = self._edit(note, index, delete, insert)
        self._notify(changes, False)
        return changes

    def set_text(self, note: str, new_text: str) -> list[Change]:
        """Applies the smallest single edit that turns the current text into ``new_text``."""
        with self.lock:
            pos, deleted, inserted = diff_edit(self.notes[note].text.text(), new_text)
            changes = self._edit(note, pos, deleted, inserted) if deleted or inserted else []
        self._notify(changes, False)
        return changes

    # ---- applying ---------------------------------------------------------------------
    def _apply(self, ch: Change) -> bool:
        body = ch.body
        t = body.get("t")
        if t == "note":
            if ch.note not in self.notes:
                self.notes[ch.note] = Note(ch.note, (ch.lamport, ch.replica))
            note = self.notes[ch.note]
        else:
            note = self.notes.get(ch.note)
            if note is None:
                return False
            if t == "set":
                key = str(body["k"])
                ts = (ch.lamport, ch.replica)
                cur = note.meta.get(key)
                if cur is None or ts > cur[1]:
                    note.meta[key] = (body.get("v"), ts)
            elif t in ("ins", "del"):
                if not note.text.apply(op_from_json(body)):
                    return False
            else:
                raise ValueError(f"unknown change type {t!r}")
        note.updated_at = max(note.updated_at, ch.at)
        note.authors.add(ch.replica)
        self.clock = max(self.clock, ch.last_lamport)
        return True

    def _record(self, ch: Change) -> None:
        self.vv[ch.replica] = ch.seq
        self.log.setdefault(ch.replica, []).append(ch)

    def receive(self, changes: Iterable[Change]) -> list[Change]:
        """Applies remote changes in any order, ignoring duplicates. Returns the ones applied now."""
        applied: list[Change] = []
        with self.lock:
            waiting = {(p.replica, p.seq) for p in self.pending}
            for ch in changes:
                if ch.seq <= self.vv.get(ch.replica, 0) or (ch.replica, ch.seq) in waiting:
                    continue
                waiting.add((ch.replica, ch.seq))
                self.pending.append(ch)
            progress = True
            while progress and self.pending:
                progress = False
                self.pending.sort(key=lambda c: (c.lamport, c.replica, c.seq))
                remaining = []
                for ch in self.pending:
                    if ch.seq != self.vv.get(ch.replica, 0) + 1 or not self._apply(ch):
                        if ch.seq > self.vv.get(ch.replica, 0):
                            remaining.append(ch)
                        continue
                    self._record(ch)
                    applied.append(ch)
                    progress = True
                self.pending = remaining
        self._notify(applied, True)
        return applied

    # ---- sync helpers -------------------------------------------------------------------
    def version_vector(self) -> dict[str, int]:
        with self.lock:
            return dict(self.vv)

    def changes_since(self, vv: dict[str, int]) -> list[Change]:
        """Changes this replica has that a peer with version vector ``vv`` lacks (in causal-friendly order)."""
        with self.lock:
            out = []
            for replica, entries in self.log.items():
                have = int(vv.get(replica, 0))
                out.extend(entries[have:])
            out.sort(key=lambda c: (c.lamport, c.replica))
            return out

    def all_changes(self) -> list[Change]:
        return self.changes_since({})

    # ---- views ---------------------------------------------------------------------------
    def visible_notes(self, include_trashed: bool = False) -> list[Note]:
        with self.lock:
            notes = [n for n in self.notes.values() if include_trashed or not n.trashed]
        return sorted(notes, key=lambda n: (not bool(n.get("pinned", False)), -n.updated_at, n.id))

    def note_history(self, note: str) -> list[Change]:
        with self.lock:
            hist = [c for entries in self.log.values() for c in entries if c.note == note]
        hist.sort(key=lambda c: (c.lamport, c.replica))
        return hist

    def text_at(self, note: str, upto: int) -> str:
        """The note's text after the first ``upto`` changes of its history (time travel)."""
        hist = self.note_history(note)[:upto]
        rga = RGA()
        waiting = [c for c in hist if c.body.get("t") in ("ins", "del")]
        progress = True
        while waiting and progress:
            progress = False
            rest = []
            for c in waiting:
                if rga.apply(op_from_json(c.body)):
                    progress = True
                else:
                    rest.append(c)
            waiting = rest
        return rga.text()

    def stats(self) -> dict:
        with self.lock:
            chars = sum(len(n.text) for n in self.notes.values())
            tomb = sum(n.text.tombstones() for n in self.notes.values())
            return {
                "notes": sum(1 for n in self.notes.values() if not n.trashed),
                "trashed": sum(1 for n in self.notes.values() if n.trashed),
                "changes": sum(len(v) for v in self.log.values()),
                "replicas": len(self.vv),
                "characters": chars,
                "tombstones": tomb,
                "pending": len(self.pending),
            }
