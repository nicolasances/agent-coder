"""The Agent frames every run with run.started and exactly one run.ended, on every path (F01 §4.1)."""

import pytest

import runner.agent as agent_module
from runner.agent import Agent, SIGTERM_STREAM_FLUSH_SECONDS, STREAM_FLUSH_SECONDS
from runner.api.storage.agent_data import TaskSpecParsingError
from runner.events.stream import EventStream
from runner.git.gitops import BaseBranchNotFoundError
from runner.model.exit_codes import EXIT_OK, EXIT_PR_NOT_FOUND, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_INFRA_FAILURE, EXIT_SIGTERM
from runner.model.task import TaskSpec

TASK = TaskSpec("t-1", "https://github.com/o/r", "https://github.com/o/r/issues/1")


class FakeStream(EventStream):

    def __init__(self, task_id):
        self.task_id = task_id
        self.calls = []

    def start(self):
        self.calls.append(("start",))

    def run_started(self, agent_type, harness, model):
        self.calls.append(("run_started", agent_type, harness, model))

    def notice(self, level, text):
        self.calls.append(("notice", level))

    def run_ended(self, exit_code, message=None):
        self.calls.append(("run_ended", exit_code, message))

    def close(self, timeout_seconds):
        self.calls.append(("close", timeout_seconds))


class FakeHarness:
    name = "fake-harness"

    def __init__(self, exit_code=EXIT_OK, raises: BaseException | None = None):
        self.exit_code = exit_code
        self.raises = raises
        self.stopped = False

    def resolved_model(self):
        return "a-model"

    def initialize(self, harness_init):
        return self

    def run_task(self, task, events, workdir=None, timeout_seconds=None):
        if self.raises is not None:
            raise self.raises

        return self.exit_code

    def stop(self):
        self.stopped = True


class FakeGit:

    def __init__(self, existing_pr=None, pr_after_run="https://pr", clone_error: Exception | None = None):
        self.prs = [existing_pr, pr_after_run]
        self.clone_error = clone_error
        self.local_path = "/workspace/r"

    def find_open_pr_url_for_issue(self, issue_url):
        return self.prs.pop(0)

    def clone_repo(self):
        if self.clone_error is not None:
            raise self.clone_error


class FakeStorage:

    def __init__(self, error: Exception | None = None):
        self.error = error

    def get_task(self):
        if self.error is not None:
            raise self.error

        return TASK


def make_agent(monkeypatch, harness=None, git=None, storage=None) -> tuple[Agent, FakeStream, FakeHarness]:
    harness = harness or FakeHarness()
    monkeypatch.setattr(agent_module, "EventStream", FakeStream)
    monkeypatch.setattr(agent_module, "Claude", lambda: harness)
    monkeypatch.setattr(agent_module, "GitOps", lambda repoURL, branch: git or FakeGit())
    monkeypatch.setattr(agent_module, "HarnessInit", lambda storage, git: None)
    monkeypatch.setattr(agent_module, "TaskDataStorage", lambda agent_name, task_id: storage or FakeStorage())

    agent = Agent("coder", "t-1", 60)

    return agent, agent.events, harness


def test_a_successful_run_starts_and_ends_the_stream(monkeypatch):
    agent, stream, _ = make_agent(monkeypatch)

    result = agent.run()

    assert result.exit_code == EXIT_OK
    assert stream.task_id == "t-1"
    assert stream.calls == [("start",), ("run_started", "coder", "fake-harness", "a-model"), ("run_ended", EXIT_OK, None), ("close", STREAM_FLUSH_SECONDS)]


@pytest.mark.parametrize("harness, git, expected", [
    (FakeHarness(exit_code=1), FakeGit(), EXIT_TASK_FAILED),
    (FakeHarness(exit_code=EXIT_TIMEOUT), FakeGit(), EXIT_TIMEOUT),
    (FakeHarness(), FakeGit(pr_after_run=None), EXIT_PR_NOT_FOUND),
])
def test_the_stream_ends_with_the_exit_code_of_the_result(monkeypatch, harness, git, expected):
    agent, stream, _ = make_agent(monkeypatch, harness=harness, git=git)

    result = agent.run()

    assert result.exit_code == expected
    assert stream.calls[-2:] == [("run_ended", expected, None), ("close", STREAM_FLUSH_SECONDS)]


def test_the_idempotency_skip_ends_the_stream_after_its_notice(monkeypatch):
    agent, stream, _ = make_agent(monkeypatch, git=FakeGit(existing_pr="https://existing"))

    result = agent.run()

    assert result.pr == "https://existing"
    assert stream.calls[-3:] == [("notice", "info"), ("run_ended", EXIT_OK, None), ("close", STREAM_FLUSH_SECONDS)]


@pytest.mark.parametrize("storage, git, expected_exit_code, expected_message", [
    (FakeStorage(TaskSpecParsingError()), None, EXIT_MALFORMED_TASK, None),
    (None, FakeGit(clone_error=BaseBranchNotFoundError("no branch dev")), EXIT_BASE_BRANCH_NOT_FOUND, "no branch dev"),
    (None, FakeGit(clone_error=RuntimeError("network down")), EXIT_INFRA_FAILURE, "network down"),
])
def test_an_exception_ends_the_stream_with_its_own_exit_code_and_is_passed_on(monkeypatch, storage, git, expected_exit_code, expected_message):
    agent, stream, _ = make_agent(monkeypatch, storage=storage, git=git)

    with pytest.raises(Exception) as raised:
        agent.run()

    assert not isinstance(raised.value, UnboundLocalError)
    assert stream.calls[-2:] == [("run_ended", expected_exit_code, expected_message), ("close", STREAM_FLUSH_SECONDS)]


def test_sigterm_stops_the_agent_then_ends_the_stream_with_the_short_flush(monkeypatch):
    agent, stream, harness = make_agent(monkeypatch, harness=FakeHarness(raises=SystemExit(EXIT_SIGTERM)))

    with pytest.raises(SystemExit):
        agent.run()

    assert harness.stopped
    assert stream.calls[-2:] == [("run_ended", EXIT_SIGTERM, None), ("close", SIGTERM_STREAM_FLUSH_SECONDS)]
