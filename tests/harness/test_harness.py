import pytest
from unittest.mock import patch

from runner.harness.harness import Harness, HarnessInit
from runner.model.task import TaskSpec


class FakeStdout:
    def __init__(self, lines: list[str]):
        self._lines = lines

    def __enter__(self) -> "FakeStdout":
        return self

    def __exit__(self, *args) -> bool:
        return False

    def __iter__(self):
        return iter(self._lines)


class FakeProc:
    def __init__(self, lines: list[str], exit_code: int = 0):
        self.stdout = FakeStdout(lines)
        self._exit_code = exit_code

    def wait(self) -> int:
        return self._exit_code


class RecordingHarness(Harness):
    """A minimal concrete Harness that records the prompt it was handed."""

    def __init__(self):
        super().__init__()
        self.received_prompt: str | None = None

    def get_secrets_names(self) -> list[str]:
        return []

    def get_llm_message(self, stdout_line: str) -> str:
        return ""

    def build_env(self, secrets: dict) -> dict:
        return {}

    def build_command(self, prompt: str, model: str | None) -> list[str]:
        self.received_prompt = prompt

        return ["fake-cli", prompt]


def a_task(issue_url: str = "https://github.com/acme/widgets/issues/7") -> TaskSpec:
    return TaskSpec(task_id="t-1", repo_url="https://github.com/acme/widgets.git", issue_url=issue_url)


def an_initialized_harness() -> RecordingHarness:
    with patch("runner.harness.harness.get_secret", return_value="tok-123"), patch.dict("os.environ", {"GCP_PID": "my-project"}, clear=False):
        return RecordingHarness().initialize(HarnessInit(agent_data_bucket="a-bucket", trace_object_path="coder/t-1/trace.json"))  # type: ignore[return-value]


def test_run_task_builds_the_fixed_implement_issue_prompt_from_the_issue_url():
    harness = an_initialized_harness()

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([])), patch("runner.harness.harness.put_object"):
        harness.run_task(a_task("https://github.com/acme/widgets/issues/7"))

    assert harness.received_prompt == "/implement issue https://github.com/acme/widgets/issues/7"


def test_run_task_prompt_varies_only_by_the_issue_url():
    harness = an_initialized_harness()

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([])), patch("runner.harness.harness.put_object"):
        harness.run_task(a_task("https://github.com/nicolasances/agent-coder/issues/5"))

    assert harness.received_prompt == "/implement issue https://github.com/nicolasances/agent-coder/issues/5"


def test_run_task_passes_the_built_prompt_through_to_the_launched_command():
    harness = an_initialized_harness()

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([])) as mock_popen, patch("runner.harness.harness.put_object"):
        harness.run_task(a_task())

    assert mock_popen.call_args.args[0] == ["fake-cli", "/implement issue https://github.com/acme/widgets/issues/7"]


def test_run_task_returns_the_subprocess_exit_code():
    harness = an_initialized_harness()

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([], exit_code=20)), patch("runner.harness.harness.put_object"):
        exit_code = harness.run_task(a_task())

    assert exit_code == 20


class StoppableProc:
    """A fake child process that records terminate/kill and can refuse to die."""

    def __init__(self, dies_on_terminate: bool = True, already_exited: bool = False):
        self.dies_on_terminate = dies_on_terminate
        self.already_exited = already_exited
        self.terminated = False
        self.killed = False

    def poll(self):
        return 0 if self.already_exited else None

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float | None = None) -> int:
        import subprocess

        if not self.dies_on_terminate and not self.killed:
            raise subprocess.TimeoutExpired("fake", timeout or 0)

        return -15


def test_stop_terminates_the_running_agent_process():
    harness = RecordingHarness()
    proc = StoppableProc()
    harness._proc = proc

    harness.stop()

    assert proc.terminated is True
    assert proc.killed is False


def test_stop_kills_an_agent_process_that_ignores_terminate():
    harness = RecordingHarness()
    proc = StoppableProc(dies_on_terminate=False)
    harness._proc = proc

    harness.stop()

    assert proc.killed is True


def test_stop_does_nothing_when_no_process_is_running():
    harness = RecordingHarness()

    harness.stop()


def test_stop_does_nothing_when_the_process_already_exited():
    harness = RecordingHarness()
    proc = StoppableProc(already_exited=True)
    harness._proc = proc

    harness.stop()

    assert proc.terminated is False


def test_run_task_returns_timeout_exit_code_and_stops_the_agent_when_time_runs_out():
    harness = an_initialized_harness()
    harness.build_command = lambda prompt, model: ["sleep", "30"]  # type: ignore[method-assign]

    with patch("runner.harness.harness.put_object"):
        started = __import__("time").monotonic()
        exit_code = harness.run_task(a_task(), timeout_seconds=0.3)
        elapsed = __import__("time").monotonic() - started

    assert exit_code == 40
    assert elapsed < 10


def test_run_task_still_writes_the_trace_after_a_timeout():
    harness = an_initialized_harness()
    harness.build_command = lambda prompt, model: ["sleep", "30"]  # type: ignore[method-assign]

    with patch("runner.harness.harness.put_object") as mock_put:
        harness.run_task(a_task(), timeout_seconds=0.3)

    assert mock_put.call_count == 1


def test_run_task_does_not_report_a_timeout_when_the_agent_finishes_in_time():
    harness = an_initialized_harness()
    harness.build_command = lambda prompt, model: ["true"]  # type: ignore[method-assign]

    with patch("runner.harness.harness.put_object"):
        exit_code = harness.run_task(a_task(), timeout_seconds=30)

    assert exit_code == 0


# --- Git identity in the agent's environment (issue #16) ---

def test_run_task_passes_the_git_identity_to_the_agent_as_author_and_committer():
    from runner.git.identity import GitIdentity

    harness = an_initialized_harness()
    harness.git_identity = GitIdentity(name="The Octocat", email="octo@example.com")

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([])) as mock_popen, patch("runner.harness.harness.put_object"):
        harness.run_task(a_task())

    env = mock_popen.call_args.kwargs["env"]

    assert (env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"], env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"]) == ("The Octocat", "octo@example.com", "The Octocat", "octo@example.com")


def test_run_task_still_passes_the_gh_token_alongside_the_git_identity():
    from runner.git.identity import GitIdentity

    harness = an_initialized_harness()
    harness.git_identity = GitIdentity(name="The Octocat", email="octo@example.com")

    with patch("runner.harness.harness.subprocess.Popen", return_value=FakeProc([])) as mock_popen, patch("runner.harness.harness.put_object"):
        harness.run_task(a_task())

    assert mock_popen.call_args.kwargs["env"]["GH_TOKEN"] == "tok-123"


# --- ape-tasks API key (issue #20) ---

def test_the_ape_tasks_api_key_is_fetched_with_the_other_secrets_at_init():
    fetched = []

    def fake_get_secret(project_id, secret_name):
        fetched.append(secret_name)

        return "value"

    with patch("runner.harness.harness.get_secret", side_effect=fake_get_secret), patch.dict("os.environ", {"GCP_PID": "my-project"}, clear=False):
        harness = RecordingHarness().initialize(HarnessInit(agent_data_bucket="a-bucket", trace_object_path="coder/t-1/trace.json"))

    assert "agent-coder-ape-api-key" in fetched
    assert harness.secrets["agent-coder-ape-api-key"] == "value"


def test_a_failure_to_fetch_the_ape_tasks_api_key_aborts_the_init():
    def fake_get_secret(project_id, secret_name):
        if secret_name == "agent-coder-ape-api-key":
            raise RuntimeError("permission denied")

        return "value"

    with patch("runner.harness.harness.get_secret", side_effect=fake_get_secret), patch.dict("os.environ", {"GCP_PID": "my-project"}, clear=False):
        with pytest.raises(RuntimeError):
            RecordingHarness().initialize(HarnessInit(agent_data_bucket="a-bucket", trace_object_path="coder/t-1/trace.json"))
