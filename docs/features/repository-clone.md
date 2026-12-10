# Repository clone

## What it does
Puts the target repository's working tree at `/workspace` so the agent has something to work on.

## Behaviour
- Runs `git clone --branch <baseBranch> <repoURL> /workspace`.
- git's stderr is read (`communicate()`), so no clone error is opaque (issue #18).
- If the base branch does not exist in the repo, it raises `BaseBranchNotFoundError`:
  `Base branch '<branch>' does not exist in <repoURL>. Check the base branch set on the task.`
  The runner maps it to exit 23 (`BASE_BRANCH_NOT_FOUND`, acked, no retry).
- Any other non-zero exit raises a `RuntimeError` whose message includes git's stderr, e.g.
  `Failed to clone <repoURL> on branch <branch>: fatal: repository '...' not found`. It stays an
  infra failure (exit 30, nacked), because it may be transient.
- Both are reported to ape-tasks as `ERRORED` with the exception text (git's message): `BASE_BRANCH_NOT_FOUND`
  and `INFRA_FAILURE` respectively ([Task status updates](./task-status-updates.md)).
- On success the clone path is exposed as `GitOps.local_path` and becomes the agent's working
  directory.
- The runner does not branch, commit, push or open the PR. The agent does that through its
  skills ([`concept.md` §3.1](../concept.md#31-the-run-lifecycle)). `GitOps` also has
  `push_branch()` and `create_pull_request()` helpers, which `main()` does not currently call.
- The clone URL is not authenticated, and the token is never put in the `origin` remote.
  The agent's `git push` authenticates through a credential helper set up in the image
  (see [Credentials](./credentials.md)).

## Where
- `runner/git/gitops.py` — `GitOps.clone_repo()`
- Tests: `tests/git/test_gitops.py`
