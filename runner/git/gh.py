from collections.abc import Callable
import os
import subprocess


def gh_runner(gh_token: str) -> Callable[[list[str]], str]:
    """A function running `gh <args>` with the given token, returning stdout."""

    def run_gh(args: list[str]) -> str:
        env = {**os.environ, "GH_TOKEN": gh_token}
        result = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)

        if result.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args[:2])} failed with exit code {result.returncode}: {result.stderr}")

        return result.stdout

    return run_gh