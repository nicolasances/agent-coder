"""Git identity of the agent's commits: the owner of the GitHub token (issue #16).

The agent commits with plain `git commit`, and the image has no user.name / user.email. So the
runner looks up who owns `coding-agent-gh-token` (`gh api user`) and hands that identity to the
agent as GIT_AUTHOR_* / GIT_COMMITTER_* environment variables.

- Name: the account's name, or its login when the name is empty.
- Email: the account's public email, or the GitHub noreply address when there is none.

Any failure (gh call, unexpected response) raises: the run aborts as an infra failure.
"""

import json
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class GitIdentity:
    name: str
    email: str

    def to_env(self) -> dict:
        """The environment variables git reads for both the author and the committer."""

        return {
            "GIT_AUTHOR_NAME": self.name,
            "GIT_AUTHOR_EMAIL": self.email,
            "GIT_COMMITTER_NAME": self.name,
            "GIT_COMMITTER_EMAIL": self.email,
        }


def lookup_git_identity(run_gh: Callable[[list[str]], str]) -> GitIdentity:
    """Look up the identity of the GitHub token's owner.

    run_gh runs `gh <args>` authenticated with the token (see pr_check.gh_runner) and returns stdout.
    """

    output = run_gh(["api", "user"])

    try:
        user = json.loads(output)
    except json.JSONDecodeError as e:
        raise ValueError(f"Unexpected response from `gh api user`: not JSON ({e})") from e

    login = user.get("login") if isinstance(user, dict) else None
    user_id = user.get("id") if isinstance(user, dict) else None

    if not login or user_id is None:
        raise ValueError("Unexpected response from `gh api user`: no login or id")

    name = (user.get("name") or "").strip() or login
    email = (user.get("email") or "").strip() or f"{user_id}+{login}@users.noreply.github.com"

    return GitIdentity(name=name, email=email)
