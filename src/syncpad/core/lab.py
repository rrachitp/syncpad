"""The convergence lab: simulated replicas edit one note over an unreliable network.

The network delays, reorders and duplicates messages, and splits the replicas into partitions that
can't talk for a while. At the end the partition heals, every replica exchanges what it is missing
(anti-entropy), and the lab checks that all replicas hold exactly the same text.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

from .workspace import Change, Workspace


@dataclass
class LabResult:
    replicas: int
    ops: int
    converged: bool
    final_length: int
    divergence: list[int] = field(default_factory=list)  # distinct texts among replicas over time
    changes_per_replica: list[int] = field(default_factory=list)
    messages: int = 0
    duplicates: int = 0
    max_pending: int = 0
    seconds: float = 0.0
    final_text: str = ""


def simulate(replicas: int = 4, ops: int = 1500, partition: float = 0.3, duplicate: float = 0.15, seed: int = 1,
             sample_every: int = 25, alphabet: str = "abcdefghij ") -> LabResult:
    rng = random.Random(seed)
    t0 = time.perf_counter()
    reps = [Workspace(f"r{i:02d}", f"Replica {i + 1}") for i in range(replicas)]
    nid = reps[0].create_note("The quick brown fox")
    for r in reps[1:]:
        r.receive(reps[0].all_changes())
    inflight: list[tuple[int, Change]] = []
    groups = [0] * replicas
    result = LabResult(replicas, ops, False, 0)
    for step in range(ops):
        if step % 200 == 0:  # re-draw the partition
            groups = [rng.random() < partition for _ in range(replicas)] if rng.random() < partition else [False] * replicas
        i = rng.randrange(replicas)
        ws = reps[i]
        length = len(ws.notes[nid].text)
        if length and rng.random() < 0.3:
            at = rng.randrange(length)
            changes = ws.edit(nid, at, min(rng.randint(1, 4), length - at), "")
        else:
            at = rng.randint(0, length)
            changes = ws.edit(nid, at, 0, "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 6))))
        for j in range(replicas):
            if j != i:
                for c in changes:
                    inflight.append((j, c))
        # Deliver a random part of the in-flight messages, in random order, sometimes twice.
        rng.shuffle(inflight)
        keep: list[tuple[int, Change]] = []
        for target, c in inflight:
            sender = int(c.replica[1:])
            if groups[target] != groups[sender] or rng.random() < 0.5:
                keep.append((target, c))
                continue
            reps[target].receive([c])
            result.messages += 1
            if rng.random() < duplicate:
                reps[target].receive([c])
                result.duplicates += 1
        inflight = keep
        result.max_pending = max(result.max_pending, max(len(r.pending) for r in reps))
        if step % sample_every == 0:
            result.divergence.append(len({r.notes[nid].text.text() for r in reps}))
    # Heal: deliver what is in flight, then anti-entropy between every pair.
    for target, c in inflight:
        reps[target].receive([c])
    for a in reps:
        for b in reps:
            if a is not b:
                b.receive(a.changes_since(b.version_vector()))
    texts = {r.notes[nid].text.text() for r in reps}
    result.divergence.append(len(texts))
    result.converged = len(texts) == 1 and all(not r.pending for r in reps)
    result.final_text = reps[0].notes[nid].text.text()
    result.final_length = len(result.final_text)
    result.changes_per_replica = [len(r.log.get(r.replica, [])) for r in reps]
    result.seconds = time.perf_counter() - t0
    return result


def benchmark(chars: int = 20000) -> dict[str, float]:
    """Typing speed (local inserts), merge speed (remote changes) and log size."""
    rng = random.Random(3)
    a = Workspace("aaaa")
    nid = a.create_note()
    t0 = time.perf_counter()
    for _k in range(chars):
        a.edit(nid, len(a.notes[nid].text) if rng.random() < 0.8 else rng.randint(0, len(a.notes[nid].text)), 0, "x")
    typing = time.perf_counter() - t0
    b = Workspace("bbbb")
    changes = a.all_changes()
    t0 = time.perf_counter()
    b.receive(changes)
    merge = time.perf_counter() - t0
    assert b.notes[nid].text.text() == a.notes[nid].text.text()
    import json

    log_bytes = sum(len(json.dumps(c.to_json(), separators=(",", ":"))) for c in changes)
    return {
        "chars": chars,
        "typing_ops_per_s": chars / typing,
        "merge_changes_per_s": len(changes) / merge,
        "log_bytes_per_char": log_bytes / chars,
    }
