"""Normalization vs denormalization and cache-aside, in miniature.

Standard library only. Fictional NorthHarvest Retail Group examples.
The point is the counts: how many rows a rename touches, and how many
times the database is hit when a cache sits in front of it.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


# --------------------------------------------------------------------------
# Denormalized by accident: the author name is copied onto every post.
# --------------------------------------------------------------------------
@dataclass
class CopiedNameStore:
    posts: list[dict] = field(default_factory=list)

    def add_posts(self, author_name: str, count: int) -> None:
        for i in range(count):
            self.posts.append({"id": len(self.posts) + 1, "author_name": author_name})

    def rename_author(self, old: str, new: str, limit: int | None = None) -> int:
        """Update copied names. Returns how many rows were touched.

        `limit` simulates a rename job that stops halfway (crash, timeout),
        which is exactly how one person ends up with two names.
        """
        touched = 0
        for post in self.posts:
            if limit is not None and touched >= limit:
                break
            if post["author_name"] == old:
                post["author_name"] = new
                touched += 1
        return touched

    def distinct_names(self) -> set[str]:
        return {p["author_name"] for p in self.posts}


# --------------------------------------------------------------------------
# Normalized: one fact, one home. Posts store only the author id.
# --------------------------------------------------------------------------
@dataclass
class NormalizedStore:
    authors: dict[int, str] = field(default_factory=dict)
    posts: list[dict] = field(default_factory=list)

    def add_author(self, author_id: int, name: str) -> None:
        self.authors[author_id] = name

    def add_posts(self, author_id: int, count: int) -> None:
        if author_id not in self.authors:
            raise KeyError(f"unknown author_id {author_id}")
        for _ in range(count):
            self.posts.append({"id": len(self.posts) + 1, "author_id": author_id})

    def rename_author(self, author_id: int, new: str) -> int:
        """Update the one home of the name. Returns rows touched: always 1."""
        if author_id not in self.authors:
            raise KeyError(f"unknown author_id {author_id}")
        self.authors[author_id] = new
        return 1

    def author_name_for_post(self, post_id: int) -> str:
        """The join, in miniature: follow the id to the one stored name."""
        post = next(p for p in self.posts if p["id"] == post_id)
        return self.authors[post["author_id"]]


# --------------------------------------------------------------------------
# Denormalized on purpose: a like-count copied onto the post row.
# Counting by scanning is always right and can be slow; the counter is
# fast and can drift. Both are shown so the trade-off is visible.
# --------------------------------------------------------------------------
@dataclass
class LikeCounts:
    likes: list[int] = field(default_factory=list)  # post_ids that were liked
    counter: dict[int, int] = field(default_factory=dict)  # denormalized copy

    def like(self, post_id: int, update_counter: bool = True) -> None:
        self.likes.append(post_id)
        if update_counter:
            self.counter[post_id] = self.counter.get(post_id, 0) + 1

    def count_by_scan(self, post_id: int) -> int:
        return sum(1 for p in self.likes if p == post_id)

    def count_by_counter(self, post_id: int) -> int:
        return self.counter.get(post_id, 0)

    def rebuild_counter(self, post_id: int) -> int:
        """Repair path every denormalized copy needs."""
        self.counter[post_id] = self.count_by_scan(post_id)
        return self.counter[post_id]


# --------------------------------------------------------------------------
# Cache-aside: check cache, on miss read the database and save a copy
# with an expiry. On write, update the database and DELETE the key.
# --------------------------------------------------------------------------
class CacheAside:
    def __init__(self, db: dict, ttl_seconds: float = 60.0, clock=time.monotonic):
        self.db = db
        self.ttl = ttl_seconds
        self.clock = clock
        self._cache: dict[str, tuple[object, float]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.db_reads = 0

    def _fresh(self, key: str):
        entry = self._cache.get(key)
        if entry is None:
            return None, False
        value, expires_at = entry
        if self.clock() >= expires_at:
            del self._cache[key]
            return None, False
        return value, True

    def get(self, key: str):
        value, ok = self._fresh(key)
        if ok:
            self.hits += 1
            return value
        self.misses += 1
        self.db_reads += 1
        value = self.db[key]
        self._cache[key] = (value, self.clock() + self.ttl)
        return value

    def update(self, key: str, value) -> None:
        """Write path: database first, then delete the cache key.

        Deleting beats updating the cache: there is no window where a
        slow reader can write an old value back over a newer one.
        """
        self.db[key] = value
        self._cache.pop(key, None)

    def invalidate(self, key: str) -> None:
        self._cache.pop(key, None)

    def crash(self) -> None:
        """Cache process dies: memory is gone, the database is untouched.
        The system gets slower, it does not lose data."""
        self._cache.clear()

    def get_or_load(self, key: str, loader):
        """Stampede protection: when a popular key expires, one caller
        reloads under a per-key lock; the rest wait, then share the copy.
        """
        value, ok = self._fresh(key)
        if ok:
            self.hits += 1
            return value
        with self._locks_guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            # Double-check: another thread may have reloaded while we waited.
            value, ok = self._fresh(key)
            if ok:
                self.hits += 1
                return value
            self.misses += 1
            value = loader(key)
            self._cache[key] = (value, self.clock() + self.ttl)
            return value


# --------------------------------------------------------------------------
# Evaluation gate: fail closed. Empty or missing checks never pass.
# --------------------------------------------------------------------------
REQUIRED_CHECKS = ("normalized_rename_one_row", "cache_hit_after_miss",
                   "delete_on_write", "stampede_single_load")


def eval_gate(checks: dict) -> tuple[bool, list[str]]:
    """Return (passed, failed_names). A check that is absent, not exactly
    True, or an empty submission all fail. There is no bypass path."""
    if not checks:
        return False, list(REQUIRED_CHECKS)
    failed = [name for name in REQUIRED_CHECKS if checks.get(name) is not True]
    return (not failed), failed
