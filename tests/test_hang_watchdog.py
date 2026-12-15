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


# -- dead-man switch (ADR 0015) ----------------------------------------------------
def test_deadman_is_off_unless_asked():
    armed = []
    wd = HangWatchdog(SimpleNamespace(emb=None), arm=lambda *a, **k: armed.append(k))
    wd.rearm()
    assert armed == []


def test_deadman_rearms_on_start_and_every_beat_and_disarms_on_stop():
    armed, disarmed = [], []
    searcher = SimpleNamespace(emb=SimpleNamespace(busy_since=None))
    wd = HangWatchdog(
        searcher,
        period_s=0.01,
        freeze_s=120,
        arm=lambda t, **k: armed.append((t, k["exit"])),
        disarm=lambda: disarmed.append(1),
    )
    wd.start()
    deadline = threading.Event()
    for _ in range(200):
        if len(armed) >= 3:
            break
        deadline.wait(0.01)
    wd.stop()
    assert len(armed) >= 3 and all(a == (120, True) for a in armed)
    assert disarmed == [1]


def test_deadman_turns_itself_off_when_it_cannot_arm():
    logs = []

    def refuse(*a, **k):
        raise RuntimeError("sys.stderr is None")

    wd = HangWatchdog(SimpleNamespace(emb=None), freeze_s=120, arm=refuse, log=lambda w, e: logs.append((w, str(e))))
    wd.rearm()
    assert wd.freeze_s is None and logs == [("watchdog", "sys.stderr is None")]
    wd.rearm()  # no second attempt, no second log line
    assert len(logs) == 1


def test_loop_keeps_beating_when_a_check_raises():
    armed, logs = [], []
    wd = HangWatchdog(
        SimpleNamespace(),
        period_s=0.01,
        freeze_s=120,
        arm=lambda *a, **k: armed.append(1),
        log=lambda w, e: logs.append(w),
    )  # no ``emb``: check() raises AttributeError on every beat
    t = threading.Thread(target=wd._loop, daemon=True)
    t.start()
    for _ in range(200):
        if len(armed) >= 3:
            break
        threading.Event().wait(0.01)
    wd.stop()
    t.join(timeout=2)
    assert len(armed) >= 3 and set(logs) == {"watchdog"}


FROZEN = r"""
import ctypes, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from recall.service import HangWatchdog

wd = HangWatchdog(SimpleNamespace(emb=SimpleNamespace(busy_since=None)), period_s=0.1, freeze_s=1.5,
                  log=lambda w, e: None).start()
time.sleep(0.5)  # the loop beats a few times
# A native call that keeps the GIL: no Python thread runs, the watchdog loop included.
if sys.platform == "win32":
    ctypes.PyDLL("kernel32").Sleep(15000)
else:
    ctypes.PyDLL(None).sleep(15)
print("not reached", flush=True)
"""


def test_deadman_ends_a_process_frozen_holding_the_gil(tmp_path):
    """The 2026-12-09 case: nothing in Python runs, yet the process must end and leave stacks."""
    import subprocess
    import sys
    import time
    from pathlib import Path

    src = str(Path(__file__).resolve().parents[1] / "src")
    script = tmp_path / "frozen.py"
    script.write_text(FROZEN, encoding="utf-8")
    t = time.monotonic()
    r = subprocess.run([sys.executable, "-I", str(script), src], capture_output=True, text=True, timeout=30)
    elapsed = time.monotonic() - t
    assert r.returncode == 1, (r.returncode, r.stderr[-500:])
    assert "not reached" not in r.stdout
    assert "Timeout" in r.stderr and "frozen.py" in r.stderr  # the stack shows where it froze
    assert elapsed < 12, elapsed  # well before the 15 s native sleep ends
