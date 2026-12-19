# Change: agent-coder feeds the live reasoning stream in ape-tasks   (2026-12-19)

## What changed
- **F01 Agent reasoning stream** (new): while a run is going on, agent-coder posts harness-agnostic
  events (`run.started`, `thinking`, `text`, `tool_call`, `tool_result`, `notice`, `run.ended`)
  to ape-tasks' `POST /tasks/{taskId}/events`, in batches, in the background, best effort.
- **Agent run**: the Claude Code adapter now also maps each stdout line to events, besides echoing
  the agent's messages and keeping the line for `trace.json`.
- **Task status updates**: no change to what is posted. The event stream is flushed (at most 10 s,
  3 s on SIGTERM) just before the final `COMPLETED`/`ERRORED` update.
- **Run trace**: no change. It stays the complete record if the live stream has gaps.

## Why
ape-tasks now stores a live event stream per task in Valkey and serves it over SSE (ape-tasks
F03, `POST /events` done in ape-tasks #11). It needs the agent to produce the events. Without
them nobody can follow a run while it's going on, only read `trace.json` afterwards.

## Impact (add / modify / remove)
- **Add**: an ape-tasks events client (outbound `POST /tasks/{taskId}/events`) with a bounded queue
  and a background sender (batching, retries, switching off on 401/403/404, bounded flush).
- **Add**: run identity (`runId`, `seq`) and the `run.started` / `notice` / `run.ended` events in
  the runner, on every path a run can end by, SIGTERM included.
- **Add**: redaction and truncation of events before they are queued.
- **Modify**: the harness adapter (Claude Code) gains the mapping from its output to events (the
  "`parse()`" half the harness abstraction was missing, `concept.md` §3.4).
- **Modify**: the runner's end of run, which now flushes the stream before the final status update.
- **Modify**: docs: features README, `concept.md` §3.4, §4.2 (the event vocabulary is now
  ape-tasks'), Appendix A, README.
- **Remove**: nothing. `trace.json`, the stdout echo, exit codes, ack/nack and the status updates
  stay as they are.

## Behavior to verify
- Every run with a task id produces exactly one `run.started` (first) and one `run.ended` (last),
  whatever its outcome, with `exitCode` and `outcome` equal to the run's exit code and its name.
- Thinking, text, tool calls and tool results of the agent show up in ape-tasks' stream within
  about a second, in order, with `seq` going up by one per event.
- No loaded secret, known token shape or `.env` content is ever sent. No event is over 32 KB, no
  batch is over 200 events or 90 KB.
- ape-tasks being down, slow or refusing calls never changes the exit code, ack/nack or status
  updates, and only delays the end of the run by the bounded flush.
- `trace.json` and the stdout echo are unchanged.

## Affected feature files
- `docs/features/F01-agent-reasoning-stream.md` (new)
- `docs/features/README.md` (feature listed)
- Read, not changed (they describe the service as it is today and should be updated when F01 is
  implemented): `docs/features/agent-run.md`, `docs/features/task-status-updates.md`,
  `docs/features/run-trace.md`
