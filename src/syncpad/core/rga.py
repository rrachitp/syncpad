"""Replicated Growable Array (RGA): a sequence CRDT for plain text, written from scratch.

Every character gets a globally unique id ``(lamport, replica)``. Ids are totally ordered by the
Lamport counter, then by replica id. A character is inserted *after* its origin (the character that
was to its left when it was typed). When two replicas insert after the same origin concurrently,
the character with the larger id goes first; because Lamport counters grow along causal chains,
everything typed after a character sorts after it as well, so a single left-to-right scan places
every insert deterministically on every replica (Roh et al., 2011).

Deletes leave tombstones so later inserts can still find their origin.

Storage is a list of blocks (each up to ``BLOCK`` items) with a visible-character count per block,
so finding the n-th visible character and inserting are O(sqrt n) instead of O(n).
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

Id = tuple[int, str]  # (lamport counter, replica id)
HEAD: Id = (0, "")    # virtual origin before the first character
BLOCK = 256


class Item:
    __slots__ = ("id", "char", "deleted", "origin", "block")

    def __init__(self, id_: Id, char: str, origin: Id):
        self.id = id_
        self.char = char
        self.deleted = False
        self.origin = origin
        self.block: list[Item] | None = None


@dataclass
class InsertRun:
    """``text`` typed after ``origin``; character k gets id ``(start + k, replica)`` and its origin
    is the previous character of the run."""
    start: int
    replica: str
    origin: Id
    text: str

    def to_json(self) -> dict:
        return {"t": "ins", "c": self.start, "r": self.replica, "o": list(self.origin), "s": self.text}


@dataclass
class DeleteSet:
    ids: list[Id]

    def to_json(self) -> dict:
        return {"t": "del", "ids": [list(i) for i in self.ids]}


Op = InsertRun | DeleteSet


def op_from_json(d: dict) -> Op:
    if d["t"] == "ins":
        return InsertRun(int(d["c"]), str(d["r"]), (int(d["o"][0]), str(d["o"][1])), str(d["s"]))
    if d["t"] == "del":
        return DeleteSet([(int(c), str(r)) for c, r in d["ids"]])
    raise ValueError(f"unknown text op {d.get('t')!r}")


class RGA:
    def __init__(self) -> None:
        self._blocks: list[list[Item]] = [[]]
        self._visible: list[int] = [0]
        self._items: dict[Id, Item] = {}
        self._length = 0
        self.max_counter = 0

    # ---- queries -----------------------------------------------------------------
    def __len__(self) -> int:
        return self._length

    def text(self) -> str:
        return "".join(it.char for b in self._blocks for it in b if not it.deleted)

    def items(self) -> Iterator[Item]:
        for b in self._blocks:
            yield from b

    def has(self, id_: Id) -> bool:
        return id_ == HEAD or id_ in self._items

    def tombstones(self) -> int:
        return len(self._items) - self._length

    def _locate_visible(self, index: int) -> tuple[int, int]:
        """Block number and offset of the ``index``-th visible character."""
        for bi, count in enumerate(self._visible):
            if index < count:
                k = -1
                for off, it in enumerate(self._blocks[bi]):
                    if not it.deleted:
                        k += 1
                        if k == index:
                            return bi, off
            index -= count
        raise IndexError("visible index out of range")

    def id_at(self, index: int) -> Id:
        """Id of the visible character at ``index`` (HEAD for -1). Used as a stable cursor anchor."""
        if index < 0:
            return HEAD
        bi, off = self._locate_visible(index)
        return self._blocks[bi][off].id

    def index_of(self, id_: Id) -> int:
        """Visible index of the character with ``id_``. For a deleted one, the index of the previous visible
        character. -1 means "before everything"."""
        if id_ == HEAD:
            return -1
        it = self._items[id_]
        block = it.block
        assert block is not None
        bi = self._block_index(block)
        before = sum(self._visible[:bi])
        off = block.index(it)
        before += sum(1 for x in block[:off] if not x.deleted)
        return before if not it.deleted else before - 1

    def _block_index(self, block: list[Item]) -> int:
        for i, b in enumerate(self._blocks):
            if b is block:
                return i
        raise KeyError("block not found")

    # ---- integration ---------------------------------------------------------------
    def _insert_after(self, origin: Id, item: Item) -> None:
        """Places ``item`` after ``origin``, skipping concurrent inserts with larger ids."""
        if origin == HEAD:
            bi, off = 0, 0
        else:
            o = self._items[origin]
            block = o.block
            assert block is not None
            bi = self._block_index(block)
            off = block.index(o) + 1
        # Skip over items with larger ids (and therefore over their whole causal subtree).
        while True:
            block = self._blocks[bi]
            if off >= len(block):
                if bi + 1 < len(self._blocks):
                    bi, off = bi + 1, 0
                    continue
                break
            if block[off].id > item.id:
                off += 1
                continue
            break
        block = self._blocks[bi]
        block.insert(off, item)
        item.block = block
        self._items[item.id] = item
        if not item.deleted:
            self._visible[bi] += 1
            self._length += 1
        if len(block) > 2 * BLOCK:
            self._split(bi)

    def _split(self, bi: int) -> None:
        block = self._blocks[bi]
        right = block[BLOCK:]
        del block[BLOCK:]
        for it in right:
            it.block = right
        self._blocks.insert(bi + 1, right)
        moved = sum(1 for it in right if not it.deleted)
        self._visible[bi] -= moved
        self._visible.insert(bi + 1, moved)

    def can_apply(self, op: Op) -> bool:
        if isinstance(op, InsertRun):
            return self.has(op.origin)
        return all(i in self._items for i in op.ids)

    def apply(self, op: Op) -> bool:
        """Applies a local or remote op. Returns False (and changes nothing) if a dependency is missing.
        Applying the same op twice is harmless."""
        if not self.can_apply(op):
            return False
        if isinstance(op, InsertRun):
            origin = op.origin
            for k, ch in enumerate(op.text):
                id_ = (op.start + k, op.replica)
                if id_ not in self._items:
                    self._insert_after(origin, Item(id_, ch, origin))
                origin = id_
            self.max_counter = max(self.max_counter, op.start + len(op.text) - 1)
        else:
            for id_ in op.ids:
                it = self._items[id_]
                if not it.deleted:
                    it.deleted = True
                    block = it.block
                    assert block is not None
                    self._visible[self._block_index(block)] -= 1
                    self._length -= 1
        return True

    # ---- local edits -----------------------------------------------------------------
    def local_insert(self, index: int, text: str, replica: str, counter: int) -> InsertRun:
        """Inserts ``text`` before visible position ``index``. ``counter`` is the first Lamport value to use."""
        if not 0 <= index <= self._length:
            raise IndexError("insert position out of range")
        op = InsertRun(counter, replica, self.id_at(index - 1), text)
        self.apply(op)
        return op

    def local_delete(self, index: int, length: int) -> DeleteSet:
        if length <= 0:
            return DeleteSet([])
        if index < 0 or index + length > self._length:
            raise IndexError("delete range out of range")
        ids: list[Id] = []
        bi, off = self._locate_visible(index)
        while len(ids) < length:
            block = self._blocks[bi]
            if off >= len(block):
                bi, off = bi + 1, 0
                continue
            if not block[off].deleted:
                ids.append(block[off].id)
            off += 1
        op = DeleteSet(ids)
        self.apply(op)
        return op

    # ---- snapshots ---------------------------------------------------------------------
    def to_snapshot(self) -> dict:
        """Compact form: runs of consecutive items from the same replica with consecutive counters and chained origins."""
        runs: list[list] = []
        for it in self.items():
            if runs:
                last = runs[-1]
                start, rep, _origin, text, dels = last
                prev_id = (start + len(text) - 1, rep)
                if it.id == (start + len(text), rep) and it.origin == prev_id:
                    last[3] = text + it.char
                    if it.deleted:
                        dels.append(len(text))
                    continue
            runs.append([it.id[0], it.id[1], [it.origin[0], it.origin[1]], it.char, [0] if it.deleted else []])
        return {"runs": runs, "max": self.max_counter}

    @classmethod
    def from_snapshot(cls, data: dict) -> RGA:
        rga = cls()
        # Items are stored in document order, so they can be appended directly.
        block = rga._blocks[0]
        for start, rep, origin, text, dels in data["runs"]:
            dead = set(dels)
            prev = (int(origin[0]), str(origin[1]))
            for k, ch in enumerate(text):
                it = Item((start + k, rep), ch, prev)
                it.deleted = k in dead
                if len(block) >= BLOCK:
                    block = []
                    rga._blocks.append(block)
                    rga._visible.append(0)
                block.append(it)
                it.block = block
                rga._items[it.id] = it
                if not it.deleted:
                    rga._visible[-1] += 1
                    rga._length += 1
                prev = it.id
        rga.max_counter = int(data.get("max", 0))
        return rga


def diff_edit(old: str, new: str) -> tuple[int, int, str]:
    """Smallest single replacement turning ``old`` into ``new``: (position, deleted length, inserted text)."""
    p = 0
    n = min(len(old), len(new))
    while p < n and old[p] == new[p]:
        p += 1
    s = 0
    while s < n - p and old[len(old) - 1 - s] == new[len(new) - 1 - s]:
        s += 1
    return p, len(old) - p - s, new[p:len(new) - s]


def runs_of(ops: Iterable[Op]) -> int:
    return sum(1 for _ in ops)
