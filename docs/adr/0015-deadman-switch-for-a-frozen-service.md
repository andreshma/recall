# 0015. Dead-man switch for a frozen service

- Status: Accepted
- Date: 2026-12-14

## Context and problem statement

[ADR 0012](0012-supervise-the-service-from-the-launcher.md) ends the service
when one embedding call runs for 60 s: `HangWatchdog`, a Python thread, reads
`busy_since`. On 2026-12-09 it did not fire:

| Time | Evidence | Reading |
|---|---|---|
| 22:36:12 | `serve.log`: DirectML error in `search` | EngineGuard takes over |
| 22:36:14 | `shadow.log`: timeout with `proof_ms: 6` | `/proof` still answered |
| 22:36:16 | `serve.log`: `session rebuilt (1)`, its last line | the new session exists |
| 22:46 → 11:28 | every hook entry times out without `proof_ms`; no `give-up` | not even `/proof`, which never touches the model, answered |

The whole process froze, and the watchdog thread with it. That is what a
native call that hangs while holding the GIL looks like: no Python thread runs
again, so no Python watchdog can see it. The launcher replaced the process
after ~13 hours, at its third check (ADR 0012). The exact call is unknown:
nothing was left to show it.

## Decision drivers

- Detect a freeze that no Python code can observe from inside.
- Leave evidence: the root cause is still open.
- Stdlib only; no extra process (ADR 0012 rejected a separate supervisor).

## Considered options

- **A second Python thread.** Rejected: it freezes with the first.
- **A separate supervisor process.** Rejected in ADR 0012; still one more
  thing to install and keep alive.
- **`faulthandler.dump_traceback_later(exit=True)` as a dead-man switch
  (chosen).** Its timer runs in a C thread that does not need the GIL.

## Decision

`HangWatchdog` re-arms `faulthandler.dump_traceback_later(FREEZE_S, exit=True,
file=sys.stderr)` when it starts and on every beat (5 s), and cancels it on
`stop()`. If the beats stop for `FREEZE_S` (120 s), faulthandler writes the
stack of every thread to `sys.stderr`, which is `serve-stderr.log` under
`pythonw`, and ends the process with exit code 1. The next session start
finds no live process and launches a clean one (ADR 0012).

A check that raises is logged and the loop keeps beating, so a bug in the
loop cannot trip the switch. If the switch cannot be armed (no usable
`stderr`), it logs `watchdog` once in `serve.log` and stays off; the 60 s
`busy_since` check is unchanged.

## Consequences

- Positive: a frozen service ends within ~2 minutes and is replaced at the
  next session start, instead of waiting for three session-start checks
  over at least ten minutes (13 hours on 2026-12-09).
- Positive: the next freeze leaves every thread's stack in
  `serve-stderr.log` (`Timeout (0:02:00)!`), which names the hung call.
- Negative: a pause over 120 s that holds the GIL but would have recovered
  (none is known: a model load takes ~15 s) now ends the process; the cost
  is one restart.
- Negative: if a sleep or hibernation were counted as elapsed time, the
  switch could fire right after resume; the cost is again one restart.
- Negative: faulthandler's timer is global to the process; nothing else in
  the service uses it.
