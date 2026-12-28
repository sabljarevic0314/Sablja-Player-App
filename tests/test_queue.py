import random

from player.playqueue import Queue


def make(n=5, start=0):
    q = Queue(random.Random(1))
    q.replace([str(i) for i in range(n)], start)
    return q


def names(items):
    return [i.path for i in items]


def test_in_order_then_stops():
    q = make(3)
    assert [q.next(True).path, q.next(True).path, q.next(True)] == ["1", "2", None]
    assert q.current.path == "2"


def test_repeat():
    q = make(2, 1)
    q.repeat = "all"
    assert q.next(True).path == "0" and q.prev().path == "1"
    q.repeat = "one"
    assert q.peek(auto=True).path == "1" and q.peek(auto=False).path == "0"


def test_shuffle_plays_everything_once():
    q = make(20, 7)
    q.set_shuffle(True)
    seen = [q.current.path]
    while q.next(True):
        seen.append(q.current.path)
    assert seen[0] == "7" and sorted(seen, key=int) == names(q.items) and seen != names(q.items)
    assert q.prev().path == seen[-2]
    q.set_shuffle(False)
    assert names(q.order) == names(q.items)


def test_add_next_and_add():
    for shuffled in (False, True):
        q = make(4, 1)
        q.set_shuffle(shuffled)
        q.add_next(["a", "b"])
        assert names(q.items) == ["0", "1", "a", "b", "2", "3"]
        assert [q.next().path, q.next().path] == ["a", "b"]
        q.add(["z"])
        assert names(q.items)[-1] == "z" and len(q.order) == 7 and q.order.index(q.items[-1]) > q._pos()


def test_remove_and_move():
    q = make(5, 1)
    assert not q.remove([q.items[0].uid])
    assert q.remove([q.items[0].uid, q.items[1].uid]) and q.current.path == "3"
    q = make(5, 1)
    q.move([q.items[0].uid, q.items[3].uid], 5)
    assert names(q.items) == ["1", "2", "4", "0", "3"] and q.next().path == "2"
    q.move([q.items[4].uid], 0)
    assert names(q.items) == ["3", "1", "2", "4", "0"]


def test_same_file_twice():
    q = Queue()
    q.replace(["x", "x", "x"])
    assert q.next().uid == q.items[1].uid and q.next().uid == q.items[2].uid and q.next() is None
