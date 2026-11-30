"""HangWatchdog: the service exits when an embedding call hangs.

Real case (2026-11-28): after a DirectML failure the warm-up on the rebuilt
session never returned; it held the Run lock, every search waited on it and
``/health`` stopped answering for three days.
"""

import threading
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from recall.embedder import OnnxEmbedder
from recall.service import HangWatchdog


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def watchdog(busy_since, clock):
    exits, logs = [], []
    searcher = SimpleNamespace(emb=SimpleNamespace(busy_since=busy_since))
    wd = HangWatchdog(
        searcher, limit_s=60, exit=exits.append, log=lambda where, e: logs.append((where, str(e))), clock=clock
    )
    return wd, searcher, exits, logs


def test_idle_or_short_calls_do_not_exit():
    clock = Clock()
    wd, searcher, exits, _ = watchdog(None, clock)
    assert not wd.check() and exits == []
    searcher.emb.busy_since = clock.t - 59
    assert not wd.check() and exits == []


def test_a_call_past_the_limit_exits_once_and_logs_why():
    clock = Clock()
    wd, _, exits, logs = watchdog(clock.t - 61, clock)
    assert wd.check()
    assert exits == [3]
    assert logs[0][0] == "give-up" and "hung for 61 s" in logs[0][1]


def test_it_follows_the_embedder_swapped_in_by_a_rebuild():
    clock = Clock()
    wd, searcher, exits, _ = watchdog(None, clock)
    searcher.emb = SimpleNamespace(busy_since=clock.t - 120)  # EngineGuard replaced it
    assert wd.check() and exits == [3]


def test_the_loop_stops_after_exiting():
    clock = Clock()
    wd, _, exits, _ = watchdog(clock.t - 600, clock)
    wd.period_s = 0.01
    t = threading.Thread(target=wd._loop)
    t.start()
    t.join(timeout=2)
    assert not t.is_alive() and exits == [3]


def test_embedder_marks_busy_only_while_running():
    emb = OnnxEmbedder.__new__(OnnxEmbedder)
    seen = []

    class Sess:
        def get_outputs(self):
            return [SimpleNamespace(name="out")]

        def run(self, names, feed):
            seen.append(emb.busy_since)
            raise RuntimeError("device removed")

    emb._sess, emb._out, emb._run_guard, emb.busy_since, emb.dim = Sess(), 0, nullcontext(), None, 4
    emb._encode = lambda texts, max_len, width=None: (np.zeros((1, 2), np.int64), np.ones((1, 2), np.int64))
    emb._feed = lambda ii, am: {}
    with pytest.raises(RuntimeError, match="device removed"):
        emb._run(["x"], 8)
    assert seen and seen[0] is not None  # set during Run
    assert emb.busy_since is None  # cleared even when Run fails
