from collections.abc import Callable
import os
import subprocess

from runner.gcp.gcp_secrets import get_secret

SECRET_NAME_CODING_AGENT_GH_TOKEN = "coding-agent-gh-token"
TARGET_DIR = "/workspace"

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
        self.token = get_secret(self.gcp_pid, SECRET_NAME_CODING_AGENT_GH_TOKEN)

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

    def __gh_runner(self) -> Callable[[list[str]], str]:
        """A function running `gh <args>` with the given token, returning stdout."""

        def run_gh(args: list[str]) -> str:
            env = {**os.environ, "GH_TOKEN": self.token}
            result = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)

            if result.returncode != 0:
                raise RuntimeError(f"gh {' '.join(args[:2])} failed with exit code {result.returncode}: {result.stderr}")

            return result.stdout

        return run_gh