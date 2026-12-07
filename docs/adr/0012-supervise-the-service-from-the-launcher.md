# 0012. Supervise the service from the launcher and from inside

- Status: Accepted
- Date: 2026-12-07

## Context and problem statement

On 2026-11-28 a DirectML call failed; the engine guard rebuilt the session and
the warm-up on the new session never returned. It held the DirectML Run lock,
every search waited on it until the request threads ran out, and `/health`
stopped answering. `start-recall.ps1` treated "alive but not answering" as
"still loading the model" and, by design, never launched a second service. The
hook went without context for three days, and nothing told the user. The
service could also keep running old code for weeks after a release, since only
a session start launches it.

## Decision drivers

- Recover without the user noticing the cause first.
- Never kill a process that is not the recall service (ADV-2: a stale
  `service.json` can point at another program's pid).
- No new process, scheduler or dependency.

## Considered options

- **Restart on the first unanswered check.** Rejected: a service loading the
  model, or busy during indexing, also misses `/health` for a while.
- **A separate supervisor process.** Rejected: one more thing to install and
  keep alive for a single-user tool.
- **Two layers (chosen):** an in-process watchdog for the case that can be
  measured exactly, and launcher escalation for everything else.

## Decision

1. **In process** (`HangWatchdog`, 0.4.3): a daemon thread ends the process
   when one embedding call has run for 60 s (a call takes ~0.1 s).
2. **Launcher escalation** (`start-recall.ps1`): each session start that finds
   the service's pid alive but not answering adds one check to
   `unresponsive.json`. After `-HangChecks` (3) checks spread over at least
   `-HangMinutes` (10), and only if the process's command line is the one the
   launcher uses or `-m recall serve`, the process is killed and a new service
   is launched. The launcher then prints one line, the only output it ever
   writes, so the session knows why its first prompts had no context.
3. **Version**: `/health` reports the package version. A healthy service whose
   version differs from the repo's, or that reports none, is restarted; it has
   proved the token and reports its own pid, so only that pid is stopped.

## Consequences

- Positive: a hang of any kind is bounded by the next few session starts over
  10 minutes instead of lasting until a reboot; a release takes effect at the
  next session start.
- Positive: a pid that is not a recall service is still never killed.
- Negative: recovery depends on sessions starting; a hang with no new session
  waits for one. Each version restart costs a model load (~15 s) during which
  the hook fails open.
- Negative: the command-line check reads process information (CIM on Windows
  PowerShell 5.1), which adds a few hundred milliseconds only on the escalation
  path.
