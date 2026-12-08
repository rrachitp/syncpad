import random

import pytest

from syncpad.core.rga import BLOCK, HEAD, RGA, DeleteSet, InsertRun, diff_edit


def test_local_edits_and_text():
    r = RGA()
    r.local_insert(0, "hello", "a", 1)
    r.local_insert(5, " world", "a", 10)
    r.local_delete(0, 1)
    r.local_insert(0, "H", "a", 20)
    assert r.text() == "Hello world"
    assert len(r) == 11
    assert r.tombstones() == 1


def test_operations_are_idempotent_and_order_independent():
    a = RGA()
    ops = [a.local_insert(0, "abc", "a", 1), a.local_insert(1, "XY", "a", 4), a.local_delete(2, 2)]
    for perm in ([0, 1, 2], [2, 1, 0], [1, 2, 0, 0, 1]):
        b = RGA()
        pending = [ops[i] for i in perm]
        while pending:
            pending = [op for op in pending if not b.apply(op)]
        assert b.text() == a.text()


def test_concurrent_runs_at_the_same_place_are_not_interleaved():
    base = RGA()
    base.local_insert(0, "[]", "0", 1)
    left = base.id_at(0)
    x = InsertRun(10, "alice", left, "hello")
    y = InsertRun(10, "bob", left, "world")
    for order in ([x, y], [y, x]):
        r = RGA.from_snapshot(base.to_snapshot())
        for op in order:
            r.apply(op)
        assert r.text() in ("[helloworld]", "[worldhello]")


@pytest.mark.parametrize("seed", range(40))
def test_random_concurrent_editing_converges(seed):
    rng = random.Random(seed)
    names = ["a", "b", "c", "d"]
    replicas = {n: RGA() for n in names}
    clocks = dict.fromkeys(names, 0)
    log = []
    for _ in range(250):
        n = rng.choice(names)
        r = replicas[n]
        clocks[n] = max(clocks[n], r.max_counter) + 1
        if len(r) and rng.random() < 0.35:
            i = rng.randrange(len(r))
            op = r.local_delete(i, min(rng.randint(1, 3), len(r) - i))
        else:
            s = "".join(rng.choice("xyz ") for _ in range(rng.randint(1, 5)))
            op = r.local_insert(rng.randint(0, len(r)), s, n, clocks[n])
            clocks[n] += len(s)
        log.append(op)
        # partial, shuffled delivery to one random replica
        if rng.random() < 0.4:
            target = replicas[rng.choice(names)]
            batch = rng.sample(log, min(len(log), 10))
            for op2 in batch:
                target.apply(op2)
    for r in replicas.values():
        pending = list(log)
        rng.shuffle(pending)
        while pending:
            before = len(pending)
            pending = [op for op in pending if not r.apply(op)]
            assert len(pending) < before
    texts = {r.text() for r in replicas.values()}
    assert len(texts) == 1


def test_blocks_split_and_lookup_stay_correct():
    r = RGA()
    ref = []
    rng = random.Random(1)
    for k in range(BLOCK * 6):
        i = rng.randint(0, len(ref))
        ch = chr(97 + k % 26)
        r.local_insert(i, ch, "a", k + 1)
        ref.insert(i, ch)
    assert r.text() == "".join(ref)
    for i in range(0, len(ref), 97):
        assert r.index_of(r.id_at(i)) == i
    assert r.index_of(HEAD) == -1


def test_snapshot_roundtrip():
    r = RGA()
    r.local_insert(0, "hello world", "a", 1)
    r.local_delete(2, 3)
    r.local_insert(4, "!!", "b", 50)
    s = RGA.from_snapshot(r.to_snapshot())
    assert s.text() == r.text()
    assert s.tombstones() == r.tombstones()
    op = InsertRun(100, "c", r.id_at(0), "Z")
    r.apply(op)
    s.apply(op)
    assert s.text() == r.text()


def test_delete_of_unknown_character_waits():
    r = RGA()
    assert not r.apply(DeleteSet([(5, "zz")]))
    assert not r.apply(InsertRun(9, "x", (4, "zz"), "a"))


@pytest.mark.parametrize("old,new", [("abc", "abc"), ("abc", "axc"), ("", "hi"), ("hello", ""), ("aaa", "aaaa"), ("abcd", "abXYcd")])
def test_diff_edit(old, new):
    p, d, ins = diff_edit(old, new)
    assert old[:p] + ins + old[p + d:] == new
