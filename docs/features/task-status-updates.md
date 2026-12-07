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

| Outcome | Status | `errorCode` / `info` |
|---|---|---|
| exit 0, open PR found | `COMPLETED` | `info: { issueURL, repoURL, prURL }` |
| exit 0, no open PR found for the issue | `ERRORED` | `PR_NOT_FOUND` |
| Idempotency skip (open PR already exists) | `COMPLETED` | `info` with the existing PR's URL |
| exit 10 | `ERRORED` | `NO_CHANGE` (`COMPLETED` requires a `prURL`) |
| exit 20 | `ERRORED` | `TASK_FAILED` |
| Missing base branch (exit 20) | `ERRORED` | `BASE_BRANCH_NOT_FOUND` |
| exit 21 | `ERRORED` | `VALIDATION_FAILED` |
| exit 30 (any exception) | `ERRORED` | `INFRA_FAILURE` |
| Skills install failed (exit 30) | `ERRORED` | `SKILLS_INSTALL_FAILED` |
| exit 40 | `ERRORED` | `TIMEOUT` |
| SIGTERM (exit 143) | `ERRORED` | `SIGTERM` |

- The PR URL comes from `gh pr list`, using the same matching as the idempotency check
  ([`runner/git/pr_check.py`](../../runner/git/pr_check.py)), after exit 0 and in the idempotency skip.
- `errorMessage` is the exception text when there is one (git's stderr, the base branch message),
  otherwise a fixed sentence per code (e.g. "The agent exited with code 20.").
- `ERRORED` is posted for infra failures too, even though the message is nacked and redelivered:
  ape-tasks allows `ERRORED → STARTED`, and `STARTED → STARTED`.
- The exit code and the ack/nack decision are the ones of the run: an `ERRORED` from `PR_NOT_FOUND`
  still exits 0.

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
- `runner/ape_tasks.py` — `ApeTasksClient.post_update()`, `ape_tasks_api_url()`, `utc_timestamp()`
- `runner/error_codes.py` — the error codes and their fixed messages
- `runner/main.py` — `execute_task()`, `run_started_task()`
- `runner/shutdown.py` — `SigtermGuard.handle()`
- `runner/git/pr_check.py` — `find_open_pr_url_for_issue()`
- `runner/harness/harness.py` — `base_secrets`
- Tests: `tests/test_ape_tasks.py`, `tests/test_main.py`, `tests/test_shutdown.py`, `tests/git/test_pr_check.py`

## Deployment prerequisites
Set `APE_TASKS_API_URL` in `toto-terra-gke/workloads/agent-coder.tf`, and grant agent-coder's
service account access to `agent-coder-ape-api-key` (`toto-terra`), before deploying.

## Out of scope
Infra changes in other repos, changes to ape-tasks, retries or queuing of failed calls, a
`summary` on `COMPLETED`, reporting failures before `STARTED`, the generic `EventSink` seam.
