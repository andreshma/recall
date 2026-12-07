"""Memory under pressure (audit 2026-12-07, finding #5).

On 2026-11-30 indexing failed out of memory on DirectML and on 2026-12-03 the
service hit a MemoryError: snapshot reloads peaked at ~3x the matrix, each
Claude session's MCP fallback kept its own DirectML model, and the indexer had
no answer to an out-of-memory error.
"""

import time

import numpy as np

import recall.search as search_mod
from recall.embedder import HashEmbedder
from recall.indexer import Indexer, _is_out_of_memory
from recall.mcp_server import LocalBackend
from recall.search import Searcher


class FakeSearcher:
    def search(self, *a, **k):
        return [{"id": 1}]


def test_mcp_fallback_runs_on_cpu_and_is_released_when_idle(monkeypatch, home):
    seen = []

    def fake_make(cfg):
        seen.append(cfg["model"]["query_providers"])
        return FakeSearcher()

    monkeypatch.setattr(search_mod, "make_searcher", fake_make)
    local = LocalBackend(idle_s=0.05)
    assert local.search(["q"], 3) == [{"id": 1}]
    assert seen == [["CPUExecutionProvider"]]  # never a DirectML session per Claude session
    end = time.monotonic() + 5
    while local._s is not None and time.monotonic() < end:
        time.sleep(0.02)
    assert local._s is None  # released after idling
    local.search(["q"], 3)
    assert len(seen) == 2  # loaded again on demand


class OomEmbedder(HashEmbedder):
    """Fails like DirectML until the batch is small enough."""

    def __init__(self):
        super().__init__()
        self.batch_size = 8
        self.tries = []

    def embed(self, texts, kind):
        self.tries.append(self.batch_size)
        if self.batch_size > 2:
            raise RuntimeError("Non-zero status code ... Status Message: bad allocation")
        return super().embed(texts, kind)


def test_indexer_halves_the_batch_on_out_of_memory(tmp_path):
    emb = OomEmbedder()
    ix = Indexer(tmp_path / "i.sqlite3", emb, quiet=True)
    out = ix._embed_docs(["a text", "another text"])
    assert out.shape == (2, emb.dim) and emb.tries == [8, 4, 2] and emb.batch_size == 2


def test_out_of_memory_detection():
    assert _is_out_of_memory(MemoryError())
    assert _is_out_of_memory(RuntimeError("... 8007000E Not enough memory resources are available ..."))
    assert not _is_out_of_memory(RuntimeError("invalid input shape"))


def test_snapshot_streams_rows_and_skips_bad_vectors(indexed):
    db, _lib, emb = indexed
    import sqlite3

    con = sqlite3.connect(db)
    good = con.execute("select count(*) from chunks").fetchone()[0]
    con.execute("update chunks set vec = x'00' where id = (select min(id) from chunks)")
    con.commit()
    con.close()
    s = Searcher(db, emb)
    assert s.size == good - 1 and s.V.shape == (good - 1, emb.dim) and s.V.dtype == np.float32
    assert len(s.pos) == s.size and s.sha.dtype == np.uint64
