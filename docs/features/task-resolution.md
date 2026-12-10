# Task resolution

## What it does
Turns a task id into a `TaskSpec`: which repo, which issue, which base branch. The task id
comes from the queued Task Message (queue mode) or from the `TASK_ID` environment variable
(local mode).

## Behaviour
- **Queue mode** (`TASK_ID` unset): the pod pulls one Pub/Sub message. It must be a Toto
  envelope (`{timestamp, cid, id, type, msg, data}`, as totoms publishes it) with
  `type: "taskRequested"` and the id in `data.taskId`. Anything else (not JSON, another type,
  no `data.taskId`, the old raw `{"taskId": "..."}` body) is acked, logged and dropped, and the
  run exits `24` (`MALFORMED_MESSAGE`). The envelope's `cid` is logged next to the task id; a missing `cid` is fine.
- `STARTED` is posted to ape-tasks before the Task File is resolved, and a resolution failure is
  reported as `ERRORED`. See [Task status updates](./task-status-updates.md).
  An empty subscription or a dropped malformed message posts nothing (there is no task id).
- A Task File in the bucket that can't be parsed (not JSON, a missing required field) exits `22`
  (`MALFORMED_TASK`, acked) and is reported as `ERRORED` / `MALFORMED_TASK`.
- **Local mode**: the task id is `TASK_ID`.
- **Task id format**: `ape-tasks` mints the id as `YYYY.MM.DD-<hash>` (UTC date + 8 random hex chars,
  e.g. `2026.11.29-3f9a1c7e`), so the Task Folder is `coder/2026.11.29-3f9a1c7e/`. agent-coder treats the id as
  **opaque** and does not validate it; ad-hoc ids such as `test-task-002` work in local mode.
- Reads `gs://{GCP_PID}-agents-data/coder/{taskId}/task.json`. The producer (`ape-tasks`)
  writes this file before publishing the message.
- JSON keys are camelCase: `taskId`, `repoURL`, `issueURL` (all required) and `baseBranch`
  (optional, defaults to `main`).
- A missing required field raises a `ValueError`. There is no free-form prompt field: a run
  is always the implementation of one specific issue.

## Where
- `runner/main.py` — `run_queued()`, `resolve_task()`, `agent_bucket()`, `task_object_path()`
- `runner/model/task.py` — `TaskSpec`
- `runner/model/task_message.py` — `TaskMessage` (the queued Toto envelope)
- `runner/gcp_storage.py` — `get_object()`
- Tests: `tests/model/test_task.py`, `tests/model/test_task_message.py`, `tests/test_main.py`
- Design: [`concept.md` §4.1, §4.4](../concept.md#41-taskspec--the-input)
