# Agent run

## What it does
Runs the agent CLI (Claude Code today) against the cloned repo and maps its outcome onto the
[exit code taxonomy](../concept.md#45-exit-code-taxonomy), which becomes the container's exit code.

## Behaviour
- The prompt is fixed: `/implement issue <issueURL>`. Only the issue varies between runs.
- The command runs with the clone as its working directory, in an environment made of the
  container's own, the harness's variables, `GH_TOKEN`, and the git identity.
- **Git identity (issue #16).** Before the clone, the runner looks up the owner of the GitHub
  token (`gh api user`) and passes it to the agent as `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL` and
  `GIT_COMMITTER_NAME`/`GIT_COMMITTER_EMAIL`. The name is the account's name, or its login if
  that's empty. The email is the account's public email, or
  `<id>+<login>@users.noreply.github.com` if there is none. If the lookup fails, the run stops as
  an infra failure (exit 30, the message is nacked) and the agent never starts.
- **Missing base branch (issue #18).** If the clone fails because the base branch does not exist,
  the run ends with exit 23 (`BASE_BRANCH_NOT_FOUND`, acked): a retry cannot fix it. Other clone
  errors remain infra failures (exit 30, nacked).
- **Exit code of the agent CLI.** The CLI cannot choose a meaningful exit code, so only `0` and `40`
  (the runner's own timeout) are kept. Any other code is a task failure (exit 20, acked).
- **PR check.** After a successful agent run (CLI exit 0) the runner looks up the open PR for the
  issue. If there is none, the run ends with exit 11 (`PR_NOT_FOUND`, acked), not 0.
- **Status reporting (issue #20).** The exit code drives the final update to ape-tasks: exit 0
  posts `COMPLETED` with the PR URL; any other code posts `ERRORED` with the code's name as
  `errorCode`. See [Task status updates](./task-status-updates.md).
- Each stdout line is parsed and the LLM's message is echoed to the container's stdout.
- **Reasoning stream (issue #24).** Each stdout line is also mapped by the adapter to harness-agnostic
  events (`thinking`, `text`, `tool_call`, `tool_result`, and the run's usage) and published on the
  run's event stream to ape-tasks. The Agent emits `run.started` before the Task File is resolved.
  See [F01 Agent reasoning stream](./F01-agent-reasoning-stream.md).
- Running before `initialize()` raises a `ValueError`.
- The harness is an abstraction (`Harness`) with one implementation, `Claude`. A new CLI
  means a new subclass.

## Where
- `runner/harness/harness.py` — `Harness.run_task()`, `build_prompt()`
- `runner/harness/claude.py` — `Claude`, `to_events()`, `usage()`
- `runner/git/identity.py` — `lookup_git_identity()`, `GitIdentity`
- `runner/main.py` — `execute_task()`, where the identity is looked up
- Tests: `tests/harness/test_harness.py`, `tests/git/test_identity.py`, `tests/test_main.py`
- Design: [`concept.md` §3.1, §4.1](../concept.md#31-the-run-lifecycle)
