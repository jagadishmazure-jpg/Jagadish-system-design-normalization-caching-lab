import threading

import pytest

from normalization_caching_lab.core import (
    CacheAside, CopiedNameStore, LikeCounts, NormalizedStore, eval_gate,
)


def test_copied_name_rename_touches_every_row():
    store = CopiedNameStore()
    store.add_posts("Asha Rao", 10_000)
    assert store.rename_author("Asha Rao", "Asha Rao-Menon") == 10_000


def test_copied_name_halfway_rename_leaves_two_names():
    store = CopiedNameStore()
    store.add_posts("Asha Rao", 10_000)
    store.rename_author("Asha Rao", "Asha Rao-Menon", limit=4_000)
    assert store.distinct_names() == {"Asha Rao", "Asha Rao-Menon"}


def test_normalized_rename_touches_one_row():
    store = NormalizedStore()
    store.add_author(7, "Asha Rao")
    store.add_posts(7, 10_000)
    assert store.rename_author(7, "Asha Rao-Menon") == 1


def test_normalized_every_post_sees_new_name():
    store = NormalizedStore()
    store.add_author(7, "Asha Rao")
    store.add_posts(7, 50)
    store.rename_author(7, "Asha Rao-Menon")
    assert {store.author_name_for_post(i) for i in range(1, 51)} == {"Asha Rao-Menon"}


def test_normalized_unknown_author_rejected():
    store = NormalizedStore()
    with pytest.raises(KeyError):
        store.add_posts(99, 1)
    with pytest.raises(KeyError):
        store.rename_author(99, "Nobody")


def test_like_count_scan_and_counter_agree_when_maintained():
    likes = LikeCounts()
    for _ in range(5):
        likes.like(42)
    assert likes.count_by_scan(42) == likes.count_by_counter(42) == 5


def test_like_counter_drifts_when_a_write_is_missed():
    likes = LikeCounts()
    likes.like(42)
    likes.like(42, update_counter=False)  # the missed copy update
    assert likes.count_by_scan(42) == 2
    assert likes.count_by_counter(42) == 1  # drift is the price of the copy


def test_like_counter_rebuild_repairs_drift():
    likes = LikeCounts()
    likes.like(42, update_counter=False)
    assert likes.rebuild_counter(42) == 1
    assert likes.count_by_counter(42) == likes.count_by_scan(42)


def make_cache(ttl=60.0):
    clock = {"now": 1000.0}
    cache = CacheAside({"product:1": "Rice 5kg"}, ttl_seconds=ttl,
                       clock=lambda: clock["now"])
    return cache, clock


def test_cache_first_read_misses_second_hits():
    cache, _ = make_cache()
    assert cache.get("product:1") == "Rice 5kg"
    assert cache.get("product:1") == "Rice 5kg"
    assert (cache.misses, cache.hits, cache.db_reads) == (1, 1, 1)


def test_cache_entry_expires_after_ttl():
    cache, clock = make_cache(ttl=60.0)
    cache.get("product:1")
    clock["now"] += 61
    cache.get("product:1")
    assert cache.db_reads == 2  # expired copy was not served


def test_cache_can_be_stale_until_deleted():
    cache, _ = make_cache()
    cache.get("product:1")
    cache.db["product:1"] = "Rice 10kg"  # someone edits behind the cache
    assert cache.get("product:1") == "Rice 5kg"  # stale copy, honestly shown
    cache.invalidate("product:1")
    assert cache.get("product:1") == "Rice 10kg"


def test_delete_on_write_serves_fresh_value():
    cache, _ = make_cache()
    cache.get("product:1")
    cache.update("product:1", "Rice 10kg")
    assert cache.get("product:1") == "Rice 10kg"
    assert cache.db["product:1"] == "Rice 10kg"


def test_cache_crash_loses_speed_not_data():
    cache, _ = make_cache()
    cache.get("product:1")
    cache.crash()
    assert cache.get("product:1") == "Rice 5kg"  # reloaded from database
    assert cache.db_reads == 2


def test_stampede_loads_once_under_lock():
    cache, _ = make_cache()
    calls = []
    barrier = threading.Barrier(8)

    def loader(key):
        calls.append(key)
        return "fresh"

    def worker(results):
        barrier.wait()
        results.append(cache.get_or_load("hot", loader))

    results = []
    threads = [threading.Thread(target=worker, args=(results,))
               for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == ["fresh"] * 8
    assert len(calls) == 1  # one reload, seven waiters shared the copy


def test_eval_gate_passes_only_when_all_checks_true():
    checks = {"normalized_rename_one_row": True, "cache_hit_after_miss": True,
              "delete_on_write": True, "stampede_single_load": True}
    assert eval_gate(checks) == (True, [])


def test_eval_gate_empty_submission_fails_closed():
    passed, failed = eval_gate({})
    assert passed is False and len(failed) == 4


def test_eval_gate_missing_check_is_rejected():
    passed, failed = eval_gate({"normalized_rename_one_row": True})
    assert passed is False and "delete_on_write" in failed


def test_eval_gate_truthy_string_does_not_bypass():
    checks = {"normalized_rename_one_row": "yes", "cache_hit_after_miss": True,
              "delete_on_write": True, "stampede_single_load": True}
    passed, failed = eval_gate(checks)
    assert passed is False and failed == ["normalized_rename_one_row"]
