# Credentials from Secret Manager

## What it does
Gives the runner and the agent the credentials they need, without ever putting one in the image or the
Task File.

## Behaviour
- At harness initialisation the runner fetches each secret the harness needs from GCP Secret
  Manager, in project `GCP_PID`, using the job's service account. Any failure to fetch aborts
  the run.
- `claude-token` — the Claude Code OAuth token, needed by the Claude harness.
- `coding-agent-gh-token` — the GitHub token, needed by every harness. It is passed to the
  agent process as `GH_TOKEN`, which `gh` reads natively.
- `git` doesn't read `GH_TOKEN`, so the image sets up a credential helper for `github.com`
  (in `/etc/gitconfig`, see the `Dockerfile`). When git asks for credentials (`get`), it answers
  `username=x-access-token` and `password=$GH_TOKEN`, read from the environment at that moment.
  It ignores `store` and `erase`. Only the helper definition is stored on disk, never the token.
  This is what lets the agent `git push` (issue #16).
- `agent-coder-ape-api-key` — the API Key the runner uses to report task status to ape-tasks
  (scope `task:update`, see [Task status updates](./task-status-updates.md)). It is in
  `Harness.base_secrets`, so, like the others, a failure to fetch it aborts the run (exit 30).
- The same token is used at startup to look up the git identity of the agent's commits: the
  token's owner (see [Agent run](./agent-run.md)).
- `GitOps.push_branch()` and `create_pull_request()` fetch the GitHub token lazily and never
  write it to `.git/config` or to disk.
- `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` come from the environment.

## Where
- `runner/gcp_secrets.py` — `get_secret()`
- `runner/harness/harness.py` — `Harness.initialize()`, `base_secrets`
- `runner/harness/claude.py` — `get_secrets_names()`
- `runner/git/gitops.py` — push and PR helpers
- `Dockerfile` — the git credential helper
- Design: [`concept.md` §4.4](../concept.md#44-environment-variable-contract)
