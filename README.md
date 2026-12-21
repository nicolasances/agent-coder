# Coding Agent

A containerised coding agent. It takes **one GitHub issue** and produces **one pull
request**, then exits.

It's part of a wider effort to automate the software development lifecycle (SDLC) through
agents: an external orchestrator hands this container a task, and the container clones the
target repository, runs an agent CLI (Claude Code today) against the working tree, commits,
pushes, opens a PR, and terminates. It holds no state between runs — the branch on GitHub
is the artifact.

For the full design and rationale behind these decisions, see
[`docs/concept.md`](docs/concept.md). For what the service does, feature by feature, see
[`docs/features/`](docs/features/README.md).

## Table of Contents

- [How it works](#how-it-works)
  - [Runtime: GKE, KEDA and Pub/Sub](#runtime-gke-keda-and-pubsub)
  - [The Task File](#the-task-file)
  - [Configuration](#configuration)
  - [Ack/nack policy](#acknack-policy)
  - [Timeouts](#timeouts)
  - [Triggering a run](#triggering-a-run)
- [Running this locally](#running-this-locally)

## How it works

Given a task, the container:

1. Pulls one task from Pub/Sub (or takes `TASK_ID` from the environment, in local mode)
2. Loads the secrets and reports `STARTED` to ape-tasks
3. Installs the latest coding skills from `nicolasances/skills-coding`
4. Resolves the task (from a Task File in GCS)
5. Skips the run if an open PR for the issue already exists
6. Clones the repository
7. Runs the agent CLI against the working tree, with a fixed prompt: `/implement issue <issueURL>`. While it works, its reasoning and tool calls are streamed live to ape-tasks ([F01](docs/features/F01-agent-reasoning-stream.md))
8. Reports `COMPLETED` (with the PR URL) or `ERRORED` to ape-tasks, acks or nacks the message by outcome, and exits with the matching exit code

The agent in step 7 does the rest itself, through its skills: reads the issue, creates a
branch named after it, edits, commits, pushes, and opens the pull request. See
[`docs/concept.md` §3.1](docs/concept.md#31-the-run-lifecycle) for why the split falls
there.

### Runtime: GKE, KEDA and Pub/Sub

The container runs as a pod of a KEDA `ScaledJob` (`agent-coder`), which starts pods from the backlog of a Pub/Sub subscription. KEDA does **not** hand the
message to the pod: the pod pulls its own task, with a synchronous pull of exactly one
message. If the pull is empty (KEDA started a pod but there is nothing left), the pod logs
it and exits `0`.

There are two environments, each with its own ScaledJob, deployed by its own workflow:

| Environment | Workflow | Trigger | GitHub env | GCP project | Namespace | Image tag |
|---|---|---|---|---|---|---|
| dev | `release-dev.yml` | `feature/**`, `issue/**` | `totoexperiments` | `totoexperiments` | `agents-dev` | `<version>-<short sha>` |
| prod | `release-prod.yml` | `main` | `totolive` | `totolive` | `agents-prod` | `<version>` |

The version is read from the `VERSION` file at the repo root. Docs-only changes
(`docs/**`, `**.md`) do not trigger a deploy.

The message is a Toto envelope (the `TotoMessage` totoms publishes, e.g. from `ape-tasks`)
carrying the task id:

```json
{ "timestamp": "2026.11.28 10:00:00", "cid": "…", "id": "…", "type": "taskRequested", "msg": "…", "data": { "taskId": "2026.11.29-3f9a1c7e" } }
```

The task id names the Task File below. It is minted by `ape-tasks` as `YYYY.MM.DD-<hash>` (UTC date + 8 random hex chars, e.g. `2026.11.29-3f9a1c7e`). agent-coder treats it as an opaque string and does not validate the format. The topic (`agentcodertasks`) and its subscription
(`agentcodertasks-sub`: exactly-once delivery, exponential retry backoff, 1-day retention, no
dead-letter topic) live in the toto project (`GCP_PID`) and are defined in `toto-terra`, with
their IAM. KEDA and the ScaledJob are in `toto-terra-gke`.

Because a run can last hours and Pub/Sub's maximum ack deadline is 600s, a background
thread extends the lease (`modify_ack_deadline(600)`) every 5 minutes until the run ends.
Failed acks and lease extensions are logged, never fatal.

### The Task File

The orchestrator writes one JSON object to
`gs://{GCP_PID}-agents-data/coder/{TASK_ID}/task.json` before starting the container:

```json
{
    "taskId": "2026.11.29-3f9a1c7e",
    "repoURL": "https://github.com/nicolasances/agent-coder.git",
    "issueURL": "https://github.com/nicolasances/agent-coder/issues/3",
    "baseBranch": "main"
}
```

`taskId`, `repoURL` and `issueURL` are required; `baseBranch` defaults to `main`. There is
no free-form prompt field — a run is always the implementation of one specific issue.

### Configuration

| Variable | Required | Notes |
|---|---|---|
| `GCP_PID` | yes | GCP project holding the `{GCP_PID}-agents-data` bucket and the Secret Manager secrets. |
| `PUBSUB_SUBSCRIPTION` | queue mode | Subscription to pull the task from, in the `GCP_PID` project (`agentcodertasks-sub`). |
| `APE_TASKS_API_URL` | yes | Base URL of ape-tasks including `/apetasks` (e.g. `https://<hostname>/apetasks`). Task status updates and the live event stream are posted there. See [Task status updates](docs/features/task-status-updates.md) and [Agent reasoning stream](docs/features/F01-agent-reasoning-stream.md). The API key `agent-coder-ape-api-key` needs the scopes `task:update` and `task:events:write`. |
| `TASK_ID` | local mode | If set, Pub/Sub is skipped entirely and this task id is run. |
| `TASK_TIMEOUT_SECONDS` | no | Internal run timeout. Default `10800` (3 hours). |

### Ack/nack policy

| Outcome | Exit code | Pub/Sub |
|---|---|---|
| PR opened, or an open PR for the issue already exists (agent not run) | `0` | ack |
| No change needed | `10` | ack |
| Agent succeeded but no open PR found | `11` | ack |
| Task failed | `20` | ack |
| Validation failed | `21` | ack |
| Task File malformed | `22` | ack |
| Base branch not found | `23` | ack |
| Pub/Sub message malformed | `24` | ack |
| Infra failure (GCS, Secret Manager, clone, push, any unexpected exception) | `30` | **nack** (redelivered) |
| Skills install failed | `31` | **nack** (redelivered) |
| Timeout | `40` | ack |
| Crash / OOM / eviction | n/a | lease expires, redelivered |
| SIGTERM | `143` | **nack immediately**, agent stopped |

There is no dead-letter topic yet: a nacked message is redelivered (with exponential backoff)
until it is acked or its 1-day retention expires, and each redelivery starts a pod. A message
that keeps failing has to be purged from the subscription by hand. A non-zero exit code from
the agent CLI other than the runner's own timeout (`40`) is treated as `20`: the CLI does not let us tell
"could not solve it" from "model unreachable", and retrying a long run is the expensive
mistake. A message that is not a Toto envelope of type `taskRequested` with a `data.taskId` is acked
and dropped (the old raw `{"taskId": "..."}` body included). The envelope's `cid` is logged
with the task id.

A duplicate is detected by looking for an open PR in the task's repo that closes the
issue (a `Closes #N`-style keyword in the PR body, as the `/implement` flow writes it).
A pushed branch with no PR is ignored and the run goes ahead normally.

### Timeouts

There are two layers. `TASK_TIMEOUT_SECONDS` (3h) is the real bound: on expiry the agent
is stopped, the run exits `40` and the message is acked. Kubernetes' `activeDeadlineSeconds`
(3h15m) is only a backstop: if it fires, the lease expires and the message is retried, up to
the message's retention (1 day).

### Triggering a run

Normally through `ape-tasks` (`POST /tasks`), which writes the Task File and publishes the
message. By hand: write the Task File to GCS, then publish a Toto envelope carrying the task id:

```bash
gcloud pubsub topics publish agentcodertasks --project <toto project> \
  --message '{"cid":"manual","type":"taskRequested","msg":"Manual run","data":{"taskId":"2026.11.29-3f9a1c7e"}}'
```

## Running this locally

This obviously has to be run in a container.

So, first build it:
```bash
docker build . -t <your-image-tag>
```

Then run it. Setting `TASK_ID` skips Pub/Sub, so no orchestrator or queue is needed. Any id works, since it is opaque: a real `YYYY.MM.DD-<hash>` id from `ape-tasks`, or an ad-hoc one such as `test-task-001` for a hand-written Task File:
```bash
 docker run --rm \
  -e GCP_PID="<your gcp project>" \    
  -e TASK_ID="<your task id>" \
  -e GOOGLE_APPLICATION_CREDENTIALS=/home/agent/adc.json \
  -v "$HOME/<location of a valid GCP key json>:/home/agent/adc.json:ro" \
  nicolasances/agent-coder
```

e.g. (an ad-hoc id, not one minted by `ape-tasks`)
```bash
 docker run --rm \
  -e GCP_PID="ASD" \    
  -e TASK_ID="test-task-001" \
  -e GOOGLE_APPLICATION_CREDENTIALS=/home/agent/adc.json \
  -v "$HOME/dev/keys/toto-ms-llm-dev.json:/home/agent/adc.json:ro" \
  nicolasances/agent-coder
```
