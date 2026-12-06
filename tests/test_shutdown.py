import pytest

from runner.model.exit_codes import EXIT_SIGTERM
from runner.util.shutdown import SigtermGuard


class FakeQueue:
    def __init__(self):
        self.nacked = 0

    def nack(self) -> bool:
        self.nacked += 1

        return True


class FakeHarness:
    def __init__(self):
        self.stopped = 0

    def stop(self) -> None:
        self.stopped += 1


def test_sigterm_stops_the_agent_nacks_and_exits():
    queue = FakeQueue()
    harness = FakeHarness()
    guard = SigtermGuard(queue)
    guard.harness = harness

    with pytest.raises(SystemExit) as exit_info:
        guard.handle(15, None)

    assert exit_info.value.code == EXIT_SIGTERM
    assert harness.stopped == 1
    assert queue.nacked == 1


def test_sigterm_before_the_agent_started_still_nacks_and_exits():
    queue = FakeQueue()
    guard = SigtermGuard(queue)

    with pytest.raises(SystemExit):
        guard.handle(15, None)

    assert queue.nacked == 1


def test_sigterm_in_local_mode_has_no_queue_to_nack():
    guard = SigtermGuard(None)

    with pytest.raises(SystemExit) as exit_info:
        guard.handle(15, None)

    assert exit_info.value.code == EXIT_SIGTERM


# --- Task status updates (issue #20) ---

class FakeApeTasks:
    def __init__(self):
        self.updates = []

    def post_update(self, task_id, status, payload, **kwargs):
        self.updates.append((task_id, status, payload, kwargs))

        return True


def test_sigterm_posts_errored_sigterm_after_the_nack_when_the_task_id_is_known():
    events = []
    queue = FakeQueue()
    queue.nack = lambda: events.append("nack") or True  # type: ignore[method-assign]
    ape = FakeApeTasks()
    original = ape.post_update
    ape.post_update = lambda *a, **k: events.append("post") or original(*a, **k)  # type: ignore[method-assign]
    guard = SigtermGuard(queue)
    guard.task_id = "t1"
    guard.ape_tasks = ape

    with pytest.raises(SystemExit):
        guard.handle(15, None)

    task_id, status, payload, kwargs = ape.updates[0]
    assert events == ["nack", "post"]
    assert (task_id, status, payload["errorCode"]) == ("t1", "ERRORED", "SIGTERM")
    assert payload["errorMessage"] == "Run interrupted by SIGTERM; the task will be redelivered."
    assert payload["timestamp"].endswith("Z")
    assert kwargs["timeout_seconds"] == 5


def test_sigterm_posts_nothing_when_the_task_id_is_not_known_yet():
    ape = FakeApeTasks()
    guard = SigtermGuard(FakeQueue())
    guard.ape_tasks = ape

    with pytest.raises(SystemExit):
        guard.handle(15, None)

    assert ape.updates == []


def test_sigterm_in_local_mode_also_posts_errored():
    ape = FakeApeTasks()
    guard = SigtermGuard(None)
    guard.task_id = "t1"
    guard.ape_tasks = ape

    with pytest.raises(SystemExit):
        guard.handle(15, None)

    assert ape.updates[0][1] == "ERRORED"
