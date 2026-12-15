# 0014. Circuit breaker in the hook against a hung service

- Status: Accepted
- Date: 2026-12-14

## Context and problem statement

On 2026-12-09 at 22:36 a DirectML call failed and the engine guard rebuilt the
session (`serve.log`: `session rebuilt (1)`). The process stayed alive but
stopped answering, and the in-process watchdog
([ADR 0012](0012-supervise-the-service-from-the-launcher.md)) did not end it.
The launcher found it unresponsive at the session starts of 05:32 and 09:09 and,
as designed, killed and relaunched it only at 11:28 on 2026-12-10, after three
checks over ten minutes.

For those ~13 hours every searched prompt waited the full 1.5 s budget
([ADR 0003](0003-fail-open-hook-budget.md)) before failing open: 101
`TimeoutError` entries in `shadow.log`, 70 of the 137 searched prompts of
2026-12-10. Failing open kept prompts intact, but the hook kept paying the
budget against a service it had every reason to believe was dead.

## Decision drivers

- The hook stays stdlib-only, fail-open and within its budget (ADR 0003).
- A slow day (p95 1.37 s against 1.5 s in the 0.4.4 window) must not trip it:
  isolated timeouts are normal.
- Recovery must be immediate once the launcher replaces the service.
- Each hook run is a separate process: state has to live on disk.

## Considered options

- **Shorter budget.** Rejected: it trades the hang for more timeouts on a
  healthy service, whose p95 is already close to the budget.
- **Check `/health` before each search.** Rejected: one more round trip on
  every prompt; a hung service makes it time out too.
- **Circuit breaker keyed by the service pid (chosen).**

## Decision

`recall_hook.py` keeps a small `breaker.json` in the state directory with the
service pid, the count of consecutive timeouts and a retry deadline:

1. Only `TimeoutError` counts. Fast failures (no service, refused connection,
   bad proof) cost milliseconds and are left alone.
2. After `hook.breaker_after` (3) consecutive timeouts, the hook skips the
   search for `hook.breaker_cooldown_s` (60 s) and logs `breaker-open` with
   `retry_s`. The first prompt after the cooldown probes the service; each
   further timeout doubles the cooldown, up to `hook.breaker_max_s` (900 s).
3. Any answer resets the count. A different pid in `service.json` (the
   launcher relaunched the service) is a fresh start.
4. A deadline further away than `breaker_max_s` (the clock went back), an
   unreadable file or a malformed value count as closed. `breaker_after: 0`
   disables the breaker.

## Consequences

- Positive: a hung service costs three budgets and then one probe per
  cooldown, instead of a budget per prompt.
- Positive: recovery is immediate after a relaunch, since the key is the pid.
- Negative: a service that recovers on its own (same pid) waits up to the
  current cooldown, at most 15 minutes, before it is asked again.
- Negative: several sessions probing at once may each send one probe; the
  file write is atomic, so the worst case is an extra timeout.
- Open: why the in-process watchdog did not end the 2026-12-09 hang is a
  separate investigation; this decision only bounds what the hook pays. See
  [ADR 0015](0015-deadman-switch-for-a-frozen-service.md).
