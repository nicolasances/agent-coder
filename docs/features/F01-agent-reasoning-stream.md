# F01 — Agent reasoning stream

![Status](https://img.shields.io/badge/status-implemented-brightgreen?style=flat-square)

> Status: implemented (issue #24). Written 2026-12-19.
> Source idea: ape-tasks [`F03-agent-reasoning-stream.md`](https://github.com/nicolasances/ape-tasks/blob/main/docs/features/F03-agent-reasoning-stream.md),
> §4.6 "Contract for agents" and §5.1 "Agent event". ape-tasks' side (`POST /tasks/{taskId}/events`) is done (ape-tasks #11).

## 1. Purpose & Scope

While agent-coder works on a task, what the agent thinks and does is only visible in the pod's
stdout (gone with the pod), and in `trace.json`, which is written once the run has ended. Nobody
can follow a run while it happens.

ape-tasks now stores a live stream of events per task (in Valkey) and serves it over SSE. This
feature makes agent-coder feed that stream: while a run is going on, agent-coder turns what the
agent CLI prints into **harness-agnostic events** (run start, thinking, text, tool calls, tool
results, notices, run end) and posts them to ape-tasks in small batches. A user who follows the
task in ape-tasks sees the agent's reasoning and tool calls within about a second of them being
printed.

Streaming is best effort. It never blocks the run, never fails it, and never changes its exit
code or the ack/nack decision: the same rule as `trace.json` and the task status updates.

**Out of scope**:
- Anything in ape-tasks: storage, SSE, archiving to `events.json`, the dashboard.
- Token-level streaming (token deltas). Events are whole blocks (ape-tasks F03 TD-06).
- Replacing or changing `trace.json`. It stays the raw, complete record of the run.
- Replacing the stdout echo of the agent's messages. It stays as it is.
- The generic `EventSink` seam and the `AgentEvent` vocabulary of `concept.md` §3.4 / §4.2. The
  vocabulary is now ape-tasks' (§5.1 of F03), and the transport is a direct HTTP client, like
  the status updates.
- Events for runs that fail before `STARTED` is posted (no task id, no key, no URL).
- Infra changes in other repos (the API key's scope), see §5 "Deployment prerequisites".
- Steering or stopping the agent from the stream.

## 2. Key Endpoints

agent-coder exposes no endpoint. This feature **consumes** one ape-tasks endpoint.

**Summary of Endpoints:**

| Endpoint Type (event or API) | Method (if API) | URL Path (if API) | Description |
|---|---|---|---|
| API (consumed, outbound) | POST | `{APE_TASKS_API_URL}/tasks/{taskId}/events` | Appends a batch of events of the current run to the task's stream in ape-tasks. |

### Endpoint: POST `{APE_TASKS_API_URL}/tasks/{taskId}/events`

**Description:**
Owned by ape-tasks (F03 §3). The body is an object with one field, `events`: an array of 1–200
events in the shape of F03 §5.1. Fields that don't belong to an event's kind are rejected.

| Response | Meaning for agent-coder |
|---|---|
| 200 `{ appended, duplicates, lastEntryId }` | Batch accepted. Duplicates (a retried batch) are harmless. |
| 400 | The batch is invalid. Logged, dropped, not retried. |
| 401 / 403 | Bad key or missing scope `task:events:write`. Logged once, streaming is switched off for the rest of the run. |
| 404 | ape-tasks doesn't know the task (typical in local mode). Logged once, streaming is switched off for the rest of the run. |
| 413 | Body too large. Logged, dropped, not retried (shouldn't happen, see the size rules in §4.5). |
| 5xx, network error, timeout | Retried with backoff (§4.5). |

**Auth:** `Authorization: Bearer <key>` with the same API key as the status updates
(`agent-coder-ape-api-key`). The key must carry the scope `task:events:write` in addition to
`task:update`.

**Expected Use Case:**
A user opens a running coding task in the dashboard (or follows `GET /apetasks/tasks/{taskId}/stream`
with `curl -N`). They see everything the agent has done since the run started, then new thinking,
messages, tool calls and tool results as they happen, and finally `run.ended` with the outcome
(ape-tasks F03 US-01, US-02, US-05).

## 4. Business Logic

### 4.1 The run and its events

- A **run** is one attempt at the task by one pod. At the start of each run agent-coder mints a
  new `runId` (a random UUID). A redelivered message gives a new run with a new `runId`.
- `seq` starts at 0 and goes up by one for each event the run **produces**, in the order they are
  produced. Events dropped on the agent side (§4.5) keep their `seq`, so the gap shows.
- `ts` is the time the event was produced, ISO 8601 UTC with milliseconds and `Z`.
- The stream covers the whole run, from right after `STARTED` is posted to just before the final
  `COMPLETED`/`ERRORED` update:
  - `run.started` is always the first event of a run, and `run.ended` always the last.
  - Exactly one `run.ended` per run, whatever the outcome: success, no PR, task failure,
    idempotency skip, clone failure, timeout, unexpected exception, SIGTERM.
- Nothing is streamed when there is no task id (empty subscription, malformed message), nor for
  failures before `STARTED` is posted. The same rule as the status updates.
- Local mode streams through the same code path.

### 4.2 Event kinds produced

| `kind` | When | Fields |
|---|---|---|
| `run.started` | Start of the run. | `agentType`: `coder`. `harness`: `claude-code`. `model`: the model the harness will run with, when known. |
| `thinking` | The agent CLI printed a complete reasoning block. | `text` |
| `text` | The agent CLI printed a complete message. | `text` |
| `tool_call` | The agent called a tool. | `toolCallId`, `name`, `input` |
| `tool_result` | A tool call returned. | `toolCallId`, `isError`, `content`, `truncated` (only when content was cut) |
| `notice` | The runner has something to say that isn't the model's output (§4.3). | `level` (`info`, `warn`, `error`), `text` |
| `run.ended` | End of the run. | `exitCode`: the run's exit code. `outcome`: the name of that exit code (§4.4). `usage`: when the harness reports it. |

### 4.3 Notices

The runner emits a `notice` for the moments a viewer would otherwise have to guess at:

| Moment | Level | Text (meaning) |
|---|---|---|
| Idempotency skip | `info` | An open PR already exists for the issue, the agent isn't run. |
| Any run that ends with a non-zero exit code, just before `run.ended` | `warn` for `TIMEOUT` and `SIGTERM`, `error` otherwise | The exception text when there is one, otherwise the exit code's fixed sentence. Same text as the `errorMessage` of the status update. |

Ending every unsuccessful run with a notice (rather than only failures outside the agent) keeps
the rule in one place, the end of the stream, and covers timeout and SIGTERM with it.

### 4.4 Mapping the harness output (Claude Code adapter)

- Mapping is done by the **harness adapter**, not by the shared runner code. Raw harness JSON
  never reaches ape-tasks. A new harness only adds its own mapping (ape-tasks F03 TD-07).
- For Claude Code's `stream-json` output:
  - an assistant message gives one event **per content block**, in order: a thinking block →
    `thinking`, a text block → `text`, a tool use block → `tool_call` (its id becomes
    `toolCallId`);
  - a tool result block (in the messages that carry tool results back to the model) →
    `tool_result`, with `toolCallId` from the tool use it answers, `isError` from the block,
    and `content` as text (structured content is flattened to text);
  - the final result line feeds `usage` in `run.ended` (token counts and cost, as reported).
    Free-form object, as ape-tasks F03 OQ-04 allows;
  - every other line (system lines, lines that aren't JSON) gives no event.
- Empty blocks (no text) give no event.
- A line that fails to map is skipped and logged. It never stops the run, and it still goes to
  `trace.json`.
- `outcome` in `run.ended` is the exit code's name from the exit code table (`COMPLETED`,
  `NO_CHANGE`, `PR_NOT_FOUND`, `TASK_FAILED`, `TIMEOUT`, `SIGTERM`, `INFRA_FAILURE`, …). This is the
  same value as `errorCode` in the status updates.

### 4.5 Sending

- Producing an event only puts it on a **bounded in-memory queue** (1000 events). The run's
  thread never waits for the network.
- When the queue is full, the **new** event is dropped (its `seq` is used up, so the gap shows)
  and a warning is logged, at most once per run.
- A background sender takes what is queued about **every 500 ms** and posts it as one batch,
  oldest first, under these limits:
  - at most 200 events per batch;
  - the serialized body stays under **90 KB** (ape-tasks accepts 100 KB in practice, F03 §3 notes);
  - each event stays under 32 KB serialized (§4.6 makes sure of it).
  If more is queued, it sends several batches in a row.
- Each call: 10 s timeout. 5xx, network errors and timeouts are retried up to 3 times with
  backoff (1 s, 2 s, 4 s), resending the same batch (ape-tasks drops duplicates by `runId` +
  `seq`). After the last attempt the batch is dropped and logged. Other responses follow the
  table in §2.
- Events are sent in `seq` order: a batch is only sent once the previous one is done (accepted,
  dropped or given up).
- **End of the run.** After `run.ended` is queued, the runner flushes the queue before posting the
  final status update, for at most **10 s**. What isn't sent by then is dropped and logged.
- **SIGTERM.** The agent is stopped first, then `run.ended` (outcome `SIGTERM`) is queued and
  flushed for at most **3 s**, before the nack and the 5 s `ERRORED` update, so that everything fits
  in Kubernetes' termination grace period.
- Failures are logged with the HTTP status and body. The API key is never logged.

### 4.6 Redaction and truncation (agent-side, before queueing)

ape-tasks stores what it receives and doesn't inspect it (F03 §4.6). agent-coder does both of
these before an event is queued:

**Redaction.** Every string in an event (including the strings nested in `tool_call.input`) is
scrubbed, and each match is replaced with `[REDACTED]`:
- the exact values of every secret loaded at startup (Claude token, GitHub token, ape-tasks API
  key, and any secret a future harness adds);
- well-known token shapes: GitHub tokens (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`),
  Anthropic keys (`sk-ant-`), `Authorization: Bearer …` values, private key blocks
  (`-----BEGIN … PRIVATE KEY-----`);
- the whole content of a tool result whose tool call read a `.env` file (`.env`, `.env.*`), and
  the `content` of a tool call that writes one.

**Truncation.** Applied after redaction:
- `tool_result.content` is cut to **8 KB**, with `truncated: true`.
- `thinking.text`, `text.text` and `notice.text` are cut to **16 KB**, ending in `… [truncated]`
  (these kinds have no `truncated` field).
- In `tool_call.input`, each string value over **4 KB** (typically the content of a file being
  written) is cut and ends in `… [truncated]`. If the event is still over 32 KB, the whole input
  is replaced with a single field holding a note that it was too large.
- No event that's still over 32 KB after this goes out: it's replaced with a `notice` (`warn`)
  saying an event was too large, so the viewer knows something is missing.

### 4.7 What doesn't change

- Every stdout line still goes to `trace.json` unchanged, and the agent's messages are still
  echoed to stdout. If the live stream has gaps, `trace.json` is the full record.
- Exit codes, ack/nack and the status updates don't change. The only visible change is the order:
  the stream is flushed (bounded, §4.5) before the final status update.

### 4.8 Where

- `runner/events/stream.py`: `EventStream`, the run's events: `runId`/`seq`, the queue, the background sender, the flush.
- `runner/events/redaction.py`: `Redactor`, secrets, token shapes, `.env` files.
- `runner/events/limits.py`: `limit_size()`, the size limits.
- `runner/model/agent_event.py`: the event kinds and notice levels.
- `runner/api/ape_tasks.py`: `ApeTasksClient.append_events()`, `AppendResult`.
- `runner/harness/claude.py`: `Claude.to_events()`, `Claude.usage()`, the mapping of Claude Code's output.
- `runner/harness/harness.py`: `Harness.run_task()` publishes each line's events.
- `runner/agent.py`: `Agent` owns the run's stream: `run.started`, the idempotency-skip notice, and `run.ended` with the bounded flush on every path (`Agent.run()`, `_end_stream()`). Exceptions are passed on to the `Runner`, which reports them and acks or nacks.
- `runner/gcp/gcp_secrets.py`: `SecretManager.loaded_values()`, the secrets to mask.
- Tests: `tests/events/`, `tests/api/test_ape_tasks_events.py`, `tests/harness/test_claude_events.py`, `tests/test_agent.py`.

## 5. Technical Decisions

| # | Decision | Rationale |
|---|----------|-----------|
| TD-01 | **Direct HTTP client to ape-tasks**, next to the status updates client. No `EventSink` seam. | ape-tasks is the only consumer and the only Valkey client (F03 TD-05). Same reasoning as the status updates: build the seam the day there's a second sink. |
| TD-02 | **Use ape-tasks' event vocabulary** (F03 §5.1), not the `AgentEvent` of `concept.md` §4.2. | ape-tasks validates the kinds and rejects anything else. `concept.md` §3.4/§4.2 should be updated to say so. |
| TD-03 | **Mapping in the harness adapter**, completing the "`parse()`" half of the harness that `concept.md` §3.4 asks for. | Harness-agnostic events are the point of F03 (TD-07). Shared code must not know Claude Code's output format. |
| TD-04 | **Same API key** as the status updates, with the extra scope `task:events:write`. | One secret, already fetched at startup. ape-tasks keeps the scopes separate (F03 TD-12). Switching to a second key later is a config change only. |
| TD-05 | **No new environment variable**, and no on/off switch. The stream goes to `APE_TASKS_API_URL`. | Fewer knobs. Streaming already fails safe: a 401/403/404 switches it off for the run. |
| TD-06 | **The stream covers the whole run** (from `STARTED` to the final update), not only the agent CLI. | A viewer has to see why a run ended before the agent started (clone failure, missing branch, idempotency skip). `run.ended` must exist in every path so that ape-tasks archives the stream (F03 §4.4). |
| TD-07 | **`outcome` = the exit code's name** (e.g. `TIMEOUT`), not the lowercase examples in F03 (`pr_opened`, …). | One vocabulary for the outcome of a run, shared with `errorCode` in the status updates. `outcome` is a free string in ape-tasks. |
| TD-08 | **Drop new events when the queue is full**, not old ones. | It's the contract (F03 §4.6). The beginning of a run stays complete, and the gap is visible through `seq`. |
| TD-09 | **Body limit 90 KB**, below ape-tasks' practical 100 KB. | Margin for the JSON envelope and size miscounts. A 413 is never retried, so we don't want to hit it. |
| TD-10 | **Redaction on the agent side**, by exact secret values plus known token shapes plus `.env` content. | The agent knows its own secrets. ape-tasks doesn't inspect content (F03 §8). Pattern matching is a safety net, not a guarantee (OQ-02). |
| TD-11 | **Truncation limits**: 8 KB for tool results (F03 OQ-03), 16 KB for text kinds, 4 KB per string in a tool input. | Enough to understand a run, safely under 32 KB per event and under the 90 KB batch limit. `trace.json` keeps the full content. |

**Deployment prerequisites:**

| Item | Owner |
|---|---|
| The API key `agent-coder-ape-api-key` carries the scope `task:events:write` (in addition to `task:update`). | ape-tasks / `toto-ms-auth` key setup (same open point as F02 OQ-01 in ape-tasks) |
| Valkey running in GKE and configured in ape-tasks. | `toto-terra-gke` #21, `toto-terra` #71 (ape-tasks F03 prerequisites) |

## 6. Success Criteria

| # | Criterion | Notes |
|---|-----------|-------|
| SC-01 | Recorded Claude Code `stream-json` lines map to the expected events: one per content block, in order; tool results linked by `toolCallId`; non-JSON, system and empty lines give none. | Table-driven unit tests over sample lines. |
| SC-02 | In every way a run can end (success, idempotency skip, no change, PR not found, task failure, clone/base branch failure, malformed Task File, unexpected exception, timeout, SIGTERM), `run.started` is the first event, `run.ended` the last, there's exactly one of each, and `exitCode`/`outcome` match the run's exit code. | Unit tests on `Agent` with a fake stream (`tests/test_agent.py`). |
| SC-03 | `seq` starts at 0 and goes up by one per produced event. A dropped event leaves a gap. A new run has a new `runId`. | |
| SC-04 | The sender batches about every 500 ms, never more than 200 events or 90 KB per batch, and sends in `seq` order. | Unit tests with a fake HTTP server or client. |
| SC-05 | 5xx, network errors and timeouts are retried 3 times with backoff, then dropped. 400/413 are not retried. 401/403/404 switch streaming off for the run and log once. | |
| SC-06 | With ape-tasks down, slow or refusing every call, the run's exit code, ack/nack and status updates are the same as without streaming, and the run isn't slower by more than the bounded flush (10 s, 3 s on SIGTERM). | |
| SC-07 | No loaded secret value, no known token shape and no `.env` content appears in any event sent. | Unit tests with planted secrets in text, tool input and tool result. |
| SC-08 | No event over 32 KB is sent. Cut content is marked (`truncated: true` or `… [truncated]`), and an event that's too large becomes a `notice`. | |
| SC-09 | `trace.json` and the stdout echo are unchanged. | Existing tests still pass. |
| SC-10 | In dev, a real run can be followed live with `curl -N` on ape-tasks' `GET /apetasks/tasks/{taskId}/stream`, from `run.started` to `run.ended`, with events showing up within about a second of the agent printing them. | ape-tasks F03 SC-11. Needs the key scope and Valkey in dev. |
| SC-11 | The features README, `concept.md` (§3.4, §4.2, Appendix A) and the README are updated to describe the stream. | |

## 7. Open Questions

| # | Question | Notes |
|---|----------|-------|
| OQ-01 | Who adds `task:events:write` to agent-coder's API key, and is it the same key or a new one? | Proposal: same key (TD-04). Needs to be done before deploying, or every batch gets a 403 and streaming switches itself off. |
| OQ-02 | Is the redaction in §4.6 enough for the repos agent-coder works on? Reasoning, tool inputs and tool results (source code, command output) get stored in Valkey for 7 days and in GCS (`events.json`) with no expiry. | Fine for personal repos. Before other teams' repos are used, check it against DR's IT- og informationssikkerhedshåndbog (same point as ape-tasks F03 OQ-05). |
| OQ-03 | Are the truncation limits right (8 KB tool results, 16 KB text, 4 KB per tool input string)? | Adjust after looking at a few real runs in the dashboard. |
| OQ-04 | Should `usage` be sent at all before ape-tasks fixes its schema (F03 OQ-04)? | Proposal: yes, as reported by the harness. It's optional and free-form. |
| OQ-05 | Should the stdout echo of the agent's messages be built from the events instead of its own parsing, so the two can't drift apart? | It would remove the duplicate parsing in the Claude adapter. Kept out of scope to leave the echo untouched. |
