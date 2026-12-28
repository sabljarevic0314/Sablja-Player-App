"""The play queue: what plays now, what comes next, shuffle and repeat. Plain logic, no engine and no UI."""

import itertools
import random

_ids = itertools.count(1)


class Item:
    """One entry. The same file can be queued twice, so entries are told apart by uid."""
    __slots__ = ("path", "uid")

    def __init__(self, path):
        self.path, self.uid = path, next(_ids)


class Queue:
    def __init__(self, rng=None):
        self.items = []         # as shown
        self.order = []         # the same items in playing order (differs only when shuffled)
        self.current = None
        self.shuffle, self.repeat = False, "off"
        self.rng = rng or random.Random()

    # ---- content
    def replace(self, paths, start=0):
        self.items = [Item(p) for p in paths]
        self.current = self.items[start] if 0 <= start < len(self.items) else None
        self._reorder()
        return self.current

    def add(self, paths):
        new = [Item(p) for p in paths]
        self.items += new
        if self.shuffle:                        # somewhere among the songs still to come
            for it in new:
                self.order.insert(self.rng.randint(self._pos() + 1, len(self.order)), it)
        else:
            self.order += new
        return new

    def add_next(self, paths):
        new = [Item(p) for p in paths]
        for lst in (self.items, self.order) if self.shuffle else (self.items,):
            at = lst.index(self.current) + 1 if self.current in lst else 0
            lst[at:at] = new
        if not self.shuffle:
            self.order = list(self.items)
        return new

    def remove(self, uids):
        """Returns True when the playing entry was among them; current then is the one that followed it."""
        uids, hit = set(uids), False
        if self.current and self.current.uid in uids:
            hit = True
            after = [i for i in self.order[self._pos() + 1:] if i.uid not in uids]
            self.current = after[0] if after else None
        self.items = [i for i in self.items if i.uid not in uids]
        self.order = [i for i in self.order if i.uid not in uids]
        return hit

    def move(self, uids, row):
        """Move entries so that they stand before the entry now at row."""
        uids = set(uids)
        moving = [i for i in self.items if i.uid in uids]
        before = [i for i in self.items[:row] if i.uid not in uids]
        after = [i for i in self.items[row:] if i.uid not in uids]
        self.items = before + moving + after
        if not self.shuffle:
            self.order = list(self.items)

    def clear(self):
        self.items, self.order, self.current = [], [], None

    # ---- modes
    def set_shuffle(self, on):
        self.shuffle = on
        self._reorder()

    def _reorder(self):
        self.order = list(self.items)
        if self.shuffle:
            self.rng.shuffle(self.order)
            if self.current:                    # the playing one first, so that everything else is still to come
                self.order.remove(self.current)
                self.order.insert(0, self.current)

    # ---- moving
    def _pos(self):
        return self.order.index(self.current) if self.current in self.order else -1

    def by_uid(self, uid):
        return next((i for i in self.items if i.uid == uid), None)

    def goto(self, uid):
        if it := self.by_uid(uid):
            self.current = it
        return it

    def peek(self, auto=True):
        """What plays after this. auto: the song ended by itself, so "repeat one" counts; the Next button skips it."""
        if not self.order:
            return None
        if auto and self.repeat == "one" and self.current:
            return self.current
        n = self._pos() + 1
        if n < len(self.order):
            return self.order[n]
        return self.order[0] if self.repeat != "off" else None

    def next(self, auto=False):
        it = self.peek(auto)
        if it:
            self.current = it
        return it

    def prev(self):
        n = self._pos() - 1
        if n < 0:
            if self.repeat == "off" or not self.order:
                return None
            n = len(self.order) - 1
        self.current = self.order[n]
        return self.current
