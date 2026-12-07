"""Search phase timings, the deadline on FTS and the cross-language FTS skip.

Measured 2026-12-07: 20 % of hook searches timed out; the service search took
p50 889 ms and the deadline only stopped embedding windows, while each window's
FTS query, the row reads and the snippets ran on. Spanish windows ran an FTS
query over a library with 25 Spanish chunks out of 73,531.
"""

import io
import json
import sys
import time

from test_service import _req

from recall import service as service_mod
from recall.search import Searcher

Q = "bounded context ubiquitous language model"
PHASES = ("emb", "vec", "fts", "rows", "snip", "win", "fts_n", "fts_skip")


def test_search_reports_phase_timings(indexed):
    db, _lib, emb = indexed
    tm: dict = {}
    hits = Searcher(db, emb).search(Q, k=3, timings=tm, snippet_chars=200)
    assert hits
    assert set(PHASES) <= set(tm) and all(isinstance(tm[k], int) and tm[k] >= 0 for k in PHASES)
    assert tm["win"] >= 1 and tm["fts_n"] + tm["fts_skip"] == tm["win"]


def test_windows_in_a_rare_language_skip_fts_without_changing_vector_results(indexed):
    db, _lib, emb = indexed
    s = Searcher(db, emb)
    base: dict = {}
    s.search(Q, k=3, timings=base)
    assert base["fts_n"] >= 1
    s.cfg["fts_min_lang_share"] = 1.1  # every language is "rare": all FTS queries skipped
    sentence = "what is a bounded context and how does the ubiquitous language apply to the model"
    tm: dict = {}
    hits = s.search(sentence, k=3, timings=tm)
    assert hits and tm["fts_n"] == 0 and tm["fts_skip"] == tm["win"]
    assert all("fts" not in h["via"] for h in hits)
    und: dict = {}
    s.search(Q, k=3, timings=und)  # too short to tell the language: its FTS query still runs
    assert und["fts_n"] >= 1


def test_a_passed_deadline_skips_fts(indexed):
    db, _lib, emb = indexed
    tm: dict = {}
    hits = Searcher(db, emb).search(Q, k=3, timings=tm, deadline=time.perf_counter() - 1)
    assert hits and tm["fts_n"] == 0 and tm["fts_skip"] == tm["win"] == 1  # first window only


def test_service_returns_timings_and_logs_slow_searches(service, monkeypatch, home):
    monkeypatch.setattr(service_mod, "SLOW_SEARCH_MS", 0)
    code, body = _req(service, "POST", "/search", {"queries": [Q], "k": 3})
    assert code == 200
    t = json.loads(body)["t"]
    assert set(PHASES) <= set(t)
    log = (home / "serve.log").read_text(encoding="utf-8")
    assert "slow-search" in log and "emb=" in log and Q not in log  # never the query text


def test_missing_streams_go_to_a_log_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    service_mod._redirect_missing_streams(tmp_path)
    print("recall: CPU fallback", file=sys.stderr)
    sys.stderr.flush()
    assert "CPU fallback" in (tmp_path / "serve-stderr.log").read_text(encoding="utf-8")
