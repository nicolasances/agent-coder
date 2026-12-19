# Task status updates

## What it does
Reports where each task is to ape-tasks, so that it knows which tasks started, completed (and
with which PR) or failed (and why). Without it every task stays `REQUESTED` forever (issue #20).

## Behaviour
- Calls `POST {APE_TASKS_API_URL}/tasks/{taskId}/updates` with `{ "status", "payload" }`, as
  specified in ape-tasks' `F02-task-status-updates.md`.
- Authenticates with an API Key: `Authorization: Bearer <key>`. The key (scope `task:update`)
  is the secret `agent-coder-ape-api-key`, fetched at harness init with the other secrets. A
  failure to fetch it aborts the run (exit 30).
- `APE_TASKS_API_URL` is the base URL of ape-tasks including `/apetasks` (the public Gateway URL).
  If it is missing the run aborts at startup (exit 30).
- `timestamp` is always ISO 8601 UTC with `Z`. `summary` is not sent.

### When updates are posted
Order of `execute_task()`:
1. Harness init (loads the secrets).
2. `STARTED` `{ timestamp }`.
3. Skills install.
4. Resolve the Task File, idempotency check, git identity, clone, agent run.
5. `COMPLETED` or `ERRORED` by outcome.

The task id is known from the Pub/Sub message (or `TASK_ID`) before the Task File is resolved.
**Nothing is posted if there is no task to pull** (empty subscription, malformed message), nor
for failures before `STARTED` (secret fetch, missing `APE_TASKS_API_URL`): there is no key or
URL to post with.

### Outcome to status

The `errorCode` is the **name** of the run's exit code, from the table in
[`concept.md` §4.5](../concept.md#45-exit-code-taxonomy). The same code decides the ack/nack.

| Outcome | Exit code | Status | `errorCode` / `info` |
|---|---|---|---|
| Open PR found | 0 | `COMPLETED` | `info: { issueURL, repoURL, prURL }` |
| Idempotency skip (open PR already exists) | 0 | `COMPLETED` | `info` with the existing PR's URL |
| Agent succeeded, no open PR found for the issue | 11 | `ERRORED` | `PR_NOT_FOUND` |
| No change needed | 10 | `ERRORED` | `NO_CHANGE` (`COMPLETED` requires a `prURL`) |
| Task failed | 20 | `ERRORED` | `TASK_FAILED` |
| Validation failed | 21 | `ERRORED` | `VALIDATION_FAILED` |
| Task File malformed | 22 | `ERRORED` | `MALFORMED_TASK` |
| Missing base branch | 23 | `ERRORED` | `BASE_BRANCH_NOT_FOUND` |
| Pub/Sub message malformed | 24 | nothing posted | no task id |
| Infra failure, or any unexpected exception | 30 | `ERRORED` | `INFRA_FAILURE` |
| Skills install failed | 31 | `ERRORED` | `SKILLS_INSTALL_FAILED` |
| Timeout | 40 | `ERRORED` | `TIMEOUT` |
| SIGTERM | 143 | `ERRORED` | `SIGTERM` |

- The PR URL comes from `gh pr list`, using the same matching as the idempotency check
  ([`runner/git/pr_check.py`](../../runner/git/pr_check.py)), after a successful agent run and in the idempotency skip.
- `errorMessage` is the exception text when there is one (git's stderr, the base branch message),
  otherwise the exit code's fixed sentence (e.g. "The agent could not complete the task."). Fixed
  sentences never quote exit code numbers. SIGTERM always sends its fixed sentence, as the text of a `SystemExit` is only a status.
- **No report is posted when there is no task id**, whatever the code.
- `ERRORED` is posted for infra failures too, even though the message is nacked and redelivered:
  ape-tasks allows `ERRORED → STARTED`, and `STARTED → STARTED`. The same goes for `SKILLS_INSTALL_FAILED`
  and `SIGTERM`, which are also nacked.
- The status and the ack/nack decision come from the same exit code, so they can't disagree.
- Just before the final update, the run's event stream is ended and flushed (at most 10 s, 3 s on
  SIGTERM), see [F01 Agent reasoning stream](./F01-agent-reasoning-stream.md). The same API key
  (with the extra scope `task:events:write`) and base URL are used for it.

### SIGTERM
After the nack and before exiting, `SigtermGuard.handle()` posts `ERRORED` (`SIGTERM`, "Run
interrupted by SIGTERM; the task will be redelivered.") with a 5s timeout, to fit in Kubernetes'
termination grace period. If SIGTERM arrives before the task id and client are known, nothing is posted.

### Failure handling: best effort
A failed update call (network error, timeout, 401, 403, 404, 409, 5xx) is logged to stdout with
the HTTP status and body, and the run carries on. It never changes the exit code or the ack/nack
decision. One attempt, 10s timeout, no retries. The API key is never logged.

### Local mode
Updates are posted in local mode too, through the same code path. A task unknown to ape-tasks
logs a 404. Local runs therefore need `APE_TASKS_API_URL` and access to the secret.

## Where
- `runner/api/ape_tasks.py` — `ApeTasksClient.post_update()`, `utc_timestamp()`
- `runner/model/exit_codes.py` — the exit code table: name (`errorCode`), fixed message, ack/nack
- `runner/outcome.py` — `exit_code_from_exception()`, `exception_message()`
- `runner/util/results.py` — `ApeReporter`
- `runner/main.py` — `execute_task()`, `run_started_task()`
- `runner/util/shutdown.py` — `SigtermGuard.handle()`
- `runner/git/pr_check.py` — `find_open_pr_url_for_issue()`
- `runner/harness/harness.py` — `base_secrets`
- Tests: `tests/test_ape_tasks.py`, `tests/test_main.py`, `tests/test_shutdown.py`, `tests/git/test_pr_check.py`

## Deployment prerequisites
Set `APE_TASKS_API_URL` in `toto-terra-gke/workloads/agent-coder.tf`, and grant agent-coder's
service account access to `agent-coder-ape-api-key` (`toto-terra`), before deploying.

## Out of scope
Infra changes in other repos, changes to ape-tasks, retries or queuing of failed calls, a
`summary` on `COMPLETED`, reporting failures before `STARTED`, the generic `EventSink` seam.
