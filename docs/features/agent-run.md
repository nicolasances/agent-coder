# Agent run

## What it does
Runs the agent CLI (Claude Code today) against the cloned repo and returns its exit code as
the container's exit code.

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
  the message is printed to stdout and the run ends with exit 20 (task failure, acked): a retry
  cannot fix it. Other clone errors remain infra failures (exit 30, nacked).
- **Status reporting (issue #20).** The exit code drives the final update to ape-tasks: after
  exit 0 the runner looks up the open PR for the issue and posts `COMPLETED` with its URL (or
  `ERRORED` / `PR_NOT_FOUND`); any other code posts `ERRORED` with the matching error code. See
  [Task status updates](./task-status-updates.md).
- Each stdout line is parsed and the LLM's message is echoed to the container's stdout.
- Running before `initialize()` raises a `ValueError`.
- The harness is an abstraction (`Harness`) with one implementation, `Claude`. A new CLI
  means a new subclass.

## Where
- `runner/harness/harness.py` — `Harness.run_task()`, `build_prompt()`
- `runner/harness/claude.py` — `Claude`
- `runner/git/identity.py` — `lookup_git_identity()`, `GitIdentity`
- `runner/main.py` — `execute_task()`, where the identity is looked up
- Tests: `tests/harness/test_harness.py`, `tests/git/test_identity.py`, `tests/test_main.py`
- Design: [`concept.md` §3.1, §4.1](../concept.md#31-the-run-lifecycle)
