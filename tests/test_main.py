"""The Runner frames every run with run.started (from the Agent) and exactly one run.ended, on every path."""

import pytest

import runner.main as main
from runner.agent import AgentRunResult
from runner.api.storage.agent_data import TaskSpecParsingError
from runner.model.exit_codes import EXIT_OK, EXIT_PR_NOT_FOUND, EXIT_MALFORMED_TASK, EXIT_INFRA_FAILURE, EXIT_SIGTERM
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import NothingToPullError

TASK = TaskSpec("t-1", "https://github.com/o/r", "https://github.com/o/r/issues/1")


class FakeStream:
    instances: list["FakeStream"] = []

    def __init__(self, ape, task_id):
        self.task_id = task_id
        self.calls = []
        FakeStream.instances.append(self)

    def start(self):
        self.calls.append(("start",))

    def run_ended(self, exit_code, message=None):
        self.calls.append(("run_ended", exit_code, message))

    def close(self, timeout_seconds):
        self.calls.append(("close", timeout_seconds))


class FakeQueue:
    def pull_task_from_queue(self):
        return "t-1"

    def extend(self):
        return True

    def ack(self):
        pass

    def nack(self):
        pass


class FakeApe:
    def __init__(self):
        self.calls = []

    def report_started(self, task_id):
        self.calls.append("STARTED")

    def report_completed(self, task_id, task, pr_url):
        self.calls.append("COMPLETED")

    def report_errored(self, task_id, exit_code, message=None, **kwargs):
        self.calls.append("ERRORED")


def make_runner(monkeypatch, agent_behaviour) -> tuple[main.Runner, FakeApe]:
    """agent_behaviour: an AgentRunResult to return, or an exception to raise from Agent.run()."""

    ape = FakeApe()

    class FakeAgent:
        def __init__(self, agent_name, task_id, timeout_seconds, events):
            self.events = events

        def run(self):
            if isinstance(agent_behaviour, BaseException):
                raise agent_behaviour

            return agent_behaviour

        def stop(self):
            pass

    FakeStream.instances = []
    monkeypatch.setattr(main.TaskQueue, "from_env", staticmethod(lambda: FakeQueue()))
    monkeypatch.setattr(main, "ApeTasksClient", lambda: ape)
    monkeypatch.setattr(main, "EventStream", FakeStream)
    monkeypatch.setattr(main, "Agent", FakeAgent)
    monkeypatch.setattr(main.SigtermGuard, "install", lambda self: None)
    monkeypatch.setattr(main, "HEARTBEAT_INTERVAL_SECONDS", 3600)

    return main.Runner(), ape


def test_a_successful_run_ends_the_stream_with_its_exit_code_and_flushes_before_the_final_status(monkeypatch):
    runner, ape = make_runner(monkeypatch, AgentRunResult(EXIT_OK, TASK, "https://pr"))

    runner.run()

    stream = FakeStream.instances[0]
    assert stream.task_id == "t-1"
    assert stream.calls == [("start",), ("run_ended", EXIT_OK, None), ("close", main.STREAM_FLUSH_SECONDS)]
    assert ape.calls == ["STARTED", "COMPLETED"]


def test_a_failed_result_ends_the_stream_with_its_exit_code(monkeypatch):
    runner, ape = make_runner(monkeypatch, AgentRunResult(EXIT_PR_NOT_FOUND, TASK))

    runner.run()

    assert ("run_ended", EXIT_PR_NOT_FOUND, None) in FakeStream.instances[0].calls


def test_an_exception_ends_the_stream_with_its_exit_code_and_message(monkeypatch):
    runner, ape = make_runner(monkeypatch, RuntimeError("clone failed"))

    exit_code = runner.run()

    assert exit_code == EXIT_INFRA_FAILURE
    assert ("run_ended", EXIT_INFRA_FAILURE, "clone failed") in FakeStream.instances[0].calls
    assert FakeStream.instances[0].calls[-1] == ("close", main.STREAM_FLUSH_SECONDS)


def test_a_typed_exception_uses_its_own_exit_code(monkeypatch):
    runner, ape = make_runner(monkeypatch, TaskSpecParsingError())

    runner.run()

    assert FakeStream.instances[0].calls[1] == ("run_ended", EXIT_MALFORMED_TASK, None)


def test_sigterm_ends_the_stream_and_flushes_with_the_short_timeout(monkeypatch):
    runner, ape = make_runner(monkeypatch, SystemExit(EXIT_SIGTERM))

    runner.run()

    assert FakeStream.instances[0].calls[1:] == [("run_ended", EXIT_SIGTERM, None), ("close", main.SIGTERM_STREAM_FLUSH_SECONDS)]
    assert ape.calls == ["STARTED", "ERRORED"]


def test_no_stream_when_there_is_nothing_to_pull(monkeypatch):
    runner, ape = make_runner(monkeypatch, AgentRunResult(EXIT_OK, TASK, "pr"))

    def nothing():
        raise NothingToPullError()

    runner.queue.pull_task_from_queue = nothing

    runner.run()

    assert FakeStream.instances == []
