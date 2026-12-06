from collections.abc import Callable
import json
import os
import re
import subprocess

from runner.gcp.gcp_secrets import SecretManager
from runner.git.gh import gh_runner
from runner.git.identity import GitIdentity
from runner.harness import harness

SECRET_NAME_CODING_AGENT_GH_TOKEN = "coding-agent-gh-token"
TARGET_DIR = "/workspace"
ISSUE_URL_PATTERN = re.compile(r"^https://github\.com/([^/]+/[^/]+)/issues/(\d+)/?$")

class BaseBranchNotFoundError(Exception):
    """The base branch of the task does not exist in the target repo. Retrying cannot fix it."""


class GitOps: 

    gcp_pid: str

    def __init__(self, repoURL: str, branch: str = "main"):

        self.repoURL = repoURL
        self.branch = branch
        self.local_path: str | None = None

        gcp_pid = os.environ.get("GCP_PID")

        if not gcp_pid: 
            raise RuntimeError("Environment variable GCP_PID is not set.")
        
        self.gcp_pid = gcp_pid
        self.token = SecretManager().get_secret(self.gcp_pid, SECRET_NAME_CODING_AGENT_GH_TOKEN)

    def clone_repo(self) -> None:

        # Clone the repository into the target directory
        proc = subprocess.Popen(["git", "clone", "--branch", self.branch, self.repoURL, TARGET_DIR], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        _, stderr = proc.communicate()

        if proc.returncode != 0:
            error_output = stderr.decode(errors="replace").strip()

            if "Remote branch" in error_output and "not found" in error_output:
                raise BaseBranchNotFoundError(f"Base branch '{self.branch}' does not exist in {self.repoURL}. Check the base branch set on the task.")

            raise RuntimeError(f"Failed to clone repository {self.repoURL} on branch {self.branch}: {error_output}")

        self.local_path = TARGET_DIR
        print(f"Successfully cloned repository {self.repoURL} on branch {self.branch} into {TARGET_DIR}")

    def push_branch(self) -> None:

        if not self.local_path:
            raise RuntimeError("Cannot push: clone_repo() must succeed before push_branch() can run.")

        authenticated_url = self.repoURL.replace("https://", f"https://x-access-token:{self.token}@", 1)

        # The token only ever appears as a one-off push argument, never persisted via
        # `git remote set-url` — it must not be written to .git/config on disk.
        proc = subprocess.Popen(["git", "push", authenticated_url, self.branch], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.local_path)

        exit_code = proc.wait()

        if exit_code != 0:
            raise RuntimeError(f"Failed to push branch {self.branch} to {self.repoURL}. Exit code: {exit_code}")
        else:
            print(f"Successfully pushed branch {self.branch} to {self.repoURL}")

    def create_pull_request(self, title: str, head: str, base: str, body: str = "") -> str:

        if not self.local_path:
            raise RuntimeError("Cannot open a pull request: clone_repo() must succeed before create_pull_request() can run.")

        env = {**os.environ, "GH_TOKEN": self.token}

        # gh reads GH_TOKEN from the environment natively — no `gh auth login` needed,
        # and the token never touches disk.
        proc = subprocess.Popen(["gh", "pr", "create", "--title", title, "--body", body, "--head", head, "--base", base], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=self.local_path, env=env)
        stdout, stderr = proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(f"Failed to create pull request for branch {head} into {base}. Exit code: {proc.returncode}. Error: {stderr}")

        return stdout.strip()

    def parse_issue_url(self, issue_url: str) -> tuple[str, int]:
        """Split https://github.com/<owner>/<repo>/issues/<n> into ("owner/repo", n)."""

        match = ISSUE_URL_PATTERN.match(issue_url)

        if not match:
            raise ValueError(f"Not a GitHub issue URL: {issue_url}")

        return match.group(1), int(match.group(2))

    def find_open_pr_for_issue(self, issue_url: str) -> dict | None:
        """The open PR linked to the issue, or None."""

        repo, issue_number = self.parse_issue_url(issue_url)

        output = gh_runner(self.token)(["pr", "list", "--repo", repo, "--state", "open", "--limit", "200", "--json", "number,url,body,closingIssuesReferences"])

        closing_keyword = re.compile(rf"\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\s+#{issue_number}\b", re.IGNORECASE)

        for pr in json.loads(output):
            linked = [ref.get("number") for ref in pr.get("closingIssuesReferences") or []]

            if issue_number in linked or closing_keyword.search(pr.get("body") or ""):
                return pr

        return None


    def find_open_pr_url_for_issue(self, issue_url: str) -> str | None:
        """The URL of the open PR linked to the issue, or None."""

        pr = self.find_open_pr_for_issue(issue_url)

        return pr.get("url") if pr else None

    def lookup_git_identity(self) -> GitIdentity:
        """Look up the identity of the GitHub token's owner.

        run_gh runs `gh <args>` authenticated with the token (see pr_check.gh_runner) and returns stdout.
        """

        output = gh_runner(self.token)(["api", "user"])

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

        print(f"Git identity for the agent's commits: {name} <{email}>", flush=True)

        return GitIdentity(name=name, email=email)