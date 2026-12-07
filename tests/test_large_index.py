"""Search cost on a production-sized index, without the model (audit 2026-12-07, #12).

The hook timeouts came from the search path once the index reached 73,531
chunks; no test exercised that size. This builds a synthetic 75,000-chunk index
(random unit vectors, FTS over random text) and bounds the search phases that
do not depend on the model: vector scoring, FTS and row reads.
"""

import random

import numpy as np
import pytest

from recall import store
from recall.embedder import HashEmbedder, index_identity
from recall.search import Searcher

N = 75_000
WORDS = [f"w{i}" for i in range(5000)] + "bounded context saga outbox error budget latency kubernetes policy".split()


@pytest.fixture(scope="module")
def large_index(tmp_path_factory):
    db = tmp_path_factory.mktemp("large") / "index.sqlite3"
    emb = HashEmbedder()
    con = store.open_rw(db)
    store.check_identity(con, index_identity(emb.identity), writing=True)
    rng = random.Random(7)
    V = np.random.default_rng(7).standard_normal((N, emb.dim)).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    rows = (
        (i + 1, f"/lib/b{i % 250}/c{i % 20}.md", "books", f"b{i % 250}", "Book", "Ch", "Sec", 1, 2, "en",
         " ".join(rng.choice(WORDS) for _ in range(40)), f"h{i}", V[i].tobytes())
        for i in range(N)
    )  # fmt: skip
    with con:
        con.executemany("insert into chunks values(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        store.bump_generation(con)
    con.close()
    return db, emb


def test_search_phases_stay_bounded_on_75k_chunks(large_index):
    db, emb = large_index
    s = Searcher(db, emb)
    assert s.size == N
    s.search("warm up the connection", k=8)
    tm: dict = {}
    hits = s.search("error budget alerting for kubernetes latency with a saga and an outbox", k=8, timings=tm)
    assert hits
    # Measured 2026-12-07 on a laptop: vec ~110 ms, fts ~40 ms, rows ~0 ms. The
    # bound is loose for slow CI machines; it catches an order-of-magnitude slip.
    assert tm["vec"] + tm["fts"] + tm["rows"] < 1500, tm


def test_a_passed_deadline_skips_fts_on_a_large_index(large_index):
    import time

    db, emb = large_index
    tm: dict = {}
    Searcher(db, emb).search("saga outbox", k=8, timings=tm, deadline=time.perf_counter() - 1)
    assert tm["fts_n"] == 0 and tm["fts_skip"] == tm["win"]
