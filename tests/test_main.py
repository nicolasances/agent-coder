import json

import pytest

from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT
from runner.main import run_local, run_queued
from runner.pubsub.task_queue import TaskQueue


class RecordingApeTasks:
    """Stands in for ApeTasksClient: records every update instead of calling ape-tasks."""

    def __init__(self):
        self.updates = []
        self.clients = []

    def __call__(self, base_url, api_key):
        self.clients.append((base_url, api_key))

        return self

    def post_update(self, task_id, status, payload, **kwargs):
        self.updates.append((task_id, status, payload))

        return True

    @property
    def statuses(self):
        return [status for _, status, _ in self.updates]


@pytest.fixture(autouse=True)
def ape(monkeypatch):
    from runner import main as runner_main

    recorder = RecordingApeTasks()
    monkeypatch.setenv("APE_TASKS_API_URL", "https://example.com/apetasks")
    monkeypatch.setattr(runner_main, "ApeTasksClient", recorder)

    return recorder


class FakeReceived:
    def __init__(self, data: str):
        self.data = data


class FakeQueue(TaskQueue):
    """A real TaskQueue with the Pub/Sub I/O faked out.

    Only pull_one/ack/nack/extend are overridden, so pull_task_from_queue (parsing, dropping
    malformed messages, signalling an empty subscription) runs the production code.
    """

    def __init__(self, received: FakeReceived | None):
        super().__init__("test-project", "test-subscription", client=object())
        self.received = received
        self.acked = 0
        self.nacked = 0
        self.extended = 0

    def extend(self) -> bool:
        self.extended += 1

        return True

    def pull_one(self):
        return self.received

    def ack(self) -> bool:
        self.acked += 1

        return True

    def nack(self) -> bool:
        self.nacked += 1

        return True


def toto_envelope(task_id: str, type: str = "taskRequested") -> str:
    return json.dumps({"timestamp": "2026.11.28 10:00:00", "cid": "cid-1", "id": task_id, "type": type, "msg": "Task requested", "data": {"taskId": task_id}})


def test_empty_pull_exits_zero_without_running_anything():
    queue = FakeQueue(None)
    executed = []

    code = run_queued(queue, lambda task_id: executed.append(task_id) or EXIT_OK)

    assert code == EXIT_OK
    assert executed == []
    assert queue.acked == 0 and queue.nacked == 0


def test_successful_run_acks_the_message():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    code = run_queued(queue, lambda task_id: EXIT_OK)

    assert code == EXIT_OK
    assert queue.acked == 1 and queue.nacked == 0


def test_the_task_id_from_the_message_is_what_gets_executed():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))
    executed = []

    run_queued(queue, lambda task_id: executed.append(task_id) or EXIT_OK)

    assert executed == ["t1"]


def test_task_failure_is_acked_so_it_is_not_retried():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    code = run_queued(queue, lambda task_id: EXIT_TASK_FAILED)

    assert code == EXIT_TASK_FAILED
    assert queue.acked == 1 and queue.nacked == 0


def test_timeout_is_acked():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    code = run_queued(queue, lambda task_id: EXIT_TIMEOUT)

    assert code == EXIT_TIMEOUT
    assert queue.acked == 1 and queue.nacked == 0


def test_infra_failure_exit_code_is_nacked_for_retry():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    code = run_queued(queue, lambda task_id: EXIT_INFRA_FAILURE)

    assert code == EXIT_INFRA_FAILURE
    assert queue.nacked == 1 and queue.acked == 0


def test_an_exception_while_executing_becomes_an_infra_failure_and_is_nacked():
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    def explode(task_id: str) -> int:
        raise RuntimeError("clone failed")

    code = run_queued(queue, explode)

    assert code == EXIT_INFRA_FAILURE
    assert queue.nacked == 1 and queue.acked == 0


def test_a_malformed_message_is_acked_as_task_failed_because_retrying_cannot_fix_it():
    queue = FakeQueue(FakeReceived("garbage"))
    executed = []

    code = run_queued(queue, lambda task_id: executed.append(task_id) or EXIT_OK)

    assert code == EXIT_TASK_FAILED
    assert executed == []
    assert queue.acked == 1 and queue.nacked == 0


def test_a_legacy_top_level_task_id_message_is_dropped_as_malformed():
    queue = FakeQueue(FakeReceived('{"taskId": "t1"}'))
    executed = []

    code = run_queued(queue, lambda task_id: executed.append(task_id) or EXIT_OK)

    assert code == EXIT_TASK_FAILED
    assert executed == []
    assert queue.acked == 1 and queue.nacked == 0


def test_a_message_of_another_type_is_dropped_without_running_anything():
    queue = FakeQueue(FakeReceived(toto_envelope("t1", type="somethingElse")))
    executed = []

    code = run_queued(queue, lambda task_id: executed.append(task_id) or EXIT_OK)

    assert code == EXIT_TASK_FAILED
    assert executed == []
    assert queue.acked == 1 and queue.nacked == 0


def test_local_mode_maps_an_exception_to_an_infra_failure_exit_code():
    from runner.main import run_local

    def explode(task_id: str) -> int:
        raise RuntimeError("secret manager unreachable")

    assert run_local("t1", explode) == EXIT_INFRA_FAILURE


def test_local_mode_returns_the_exit_code_of_the_run():
    from runner.main import run_local

    assert run_local("t1", lambda task_id: EXIT_TASK_FAILED) == EXIT_TASK_FAILED


def test_the_lease_is_extended_while_the_task_runs():
    import time

    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    def slow_run(task_id: str) -> int:
        time.sleep(0.2)

        return EXIT_OK

    run_queued(queue, slow_run, heartbeat_interval_seconds=0.02)

    assert queue.extended >= 2


def test_the_lease_stops_being_extended_once_the_task_is_settled():
    import time

    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    run_queued(queue, lambda task_id: EXIT_OK, heartbeat_interval_seconds=0.02)
    extended_at_settle = queue.extended
    time.sleep(0.1)

    assert queue.extended == extended_at_settle


def test_task_timeout_defaults_to_three_hours(monkeypatch):
    from runner.main import task_timeout_seconds

    monkeypatch.delenv("TASK_TIMEOUT_SECONDS", raising=False)

    assert task_timeout_seconds() == 10800


def test_task_timeout_can_be_overridden_by_the_environment(monkeypatch):
    from runner.main import task_timeout_seconds

    monkeypatch.setenv("TASK_TIMEOUT_SECONDS", "120")

    assert task_timeout_seconds() == 120


# --- Skills are installed right after harness init and STARTED (docs/features/skills-at-startup.md) ---

def test_execute_task_exits_30_and_never_starts_the_agent_when_skills_install_fails():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main
    from runner.util.skills import SkillsInstallError

    harness = MagicMock()

    with patch.object(runner_main, "install_skills", side_effect=SkillsInstallError("boom")), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task") as mock_resolve_task, patch.object(runner_main, "GitOps") as mock_git_ops:
        mock_claude.return_value.initialize.return_value = harness

        exit_code = runner_main.execute_task("t1")

    assert exit_code == EXIT_INFRA_FAILURE
    harness.run_task.assert_not_called()
    mock_resolve_task.assert_not_called()
    mock_git_ops.assert_not_called()


def test_execute_task_installs_skills_before_running_the_harness():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    calls = []
    harness = MagicMock()
    harness.run_task.side_effect = lambda *a, **k: calls.append("run_task") or 0

    with patch.object(runner_main, "install_skills", side_effect=lambda: calls.append("install_skills")), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness

        exit_code = runner_main.execute_task("t1")

    assert exit_code == EXIT_OK
    assert calls == ["install_skills", "run_task"]


# --- Git identity of the token owner (issue #16) ---

def test_execute_task_gives_the_harness_the_identity_of_the_github_token_owner():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main
    from runner.git.identity import GitIdentity

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}
    harness.run_task.return_value = 0
    identity = GitIdentity(name="The Octocat", email="octo@example.com")

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner") as mock_gh_runner, patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity", return_value=identity) as mock_lookup:
        mock_claude.return_value.initialize.return_value = harness

        runner_main.execute_task("t1")

    mock_gh_runner.assert_any_call("tok-123")
    mock_lookup.assert_called_once_with(mock_gh_runner.return_value)
    assert harness.git_identity == identity


def test_a_failed_identity_lookup_is_an_infra_failure_and_the_agent_never_starts():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity", side_effect=RuntimeError("HTTP 401")):
        mock_claude.return_value.initialize.return_value = harness

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_INFRA_FAILURE
    harness.run_task.assert_not_called()


def test_a_failed_identity_lookup_from_the_queue_is_nacked_for_retry():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity", side_effect=RuntimeError("HTTP 401")):
        mock_claude.return_value.initialize.return_value = harness

        exit_code = run_queued(queue, runner_main.execute_task)

    assert exit_code == EXIT_INFRA_FAILURE
    assert queue.nacked == 1


# --- Clone failures (issue #18) ---

def test_a_missing_base_branch_is_a_task_failure_with_its_message_printed(capsys):
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main
    from runner.git.gitops import BaseBranchNotFoundError

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = BaseBranchNotFoundError("Base branch 'main' does not exist in https://github.com/acme/widgets.git. Check the base branch set on the task.")

        exit_code = runner_main.execute_task("t1")

    assert exit_code == EXIT_TASK_FAILED
    assert "Base branch 'main' does not exist" in capsys.readouterr().out
    harness.run_task.assert_not_called()


def test_a_missing_base_branch_from_the_queue_is_acked_so_it_is_not_retried():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main
    from runner.git.gitops import BaseBranchNotFoundError

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = BaseBranchNotFoundError("nope")

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_TASK_FAILED


def test_any_other_clone_error_stays_an_infra_failure():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", return_value=None), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = RuntimeError("Failed to clone: network down")

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_INFRA_FAILURE


# --- Task status updates (issue #20) ---

def run_with(ape_scenario, *, install_skills=None, pr_urls=(None, None), run_exit=0, clone_error=None, resolve_error=None, identity_error=None, secrets=None, guard=None):
    """Run execute_task('t1') with every collaborator faked. pr_urls = (idempotency lookup, post-run lookup)."""

    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = secrets if secrets is not None else {"coding-agent-gh-token": "tok-123", "agent-coder-ape-api-key": "key-1"}
    harness.run_task.return_value = run_exit
    task = MagicMock(issue_url="https://github.com/acme/widgets/issues/7", repo_url="https://github.com/acme/widgets.git", base_branch="main")

    with patch.object(runner_main, "install_skills", side_effect=install_skills), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task", return_value=task, side_effect=resolve_error), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "find_open_pr_url_for_issue", side_effect=list(pr_urls)), patch.object(runner_main, "lookup_git_identity", side_effect=identity_error):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = clone_error

        return runner_main.execute_task("t1", guard)


def test_a_run_that_opened_a_pr_posts_started_then_completed_with_the_pr_url(ape):
    code = run_with(ape, pr_urls=(None, "https://github.com/acme/widgets/pull/9"))

    assert code == EXIT_OK
    assert ape.statuses == ["STARTED", "COMPLETED"]
    assert ape.updates[1][2]["info"] == {"issueURL": "https://github.com/acme/widgets/issues/7", "repoURL": "https://github.com/acme/widgets.git", "prURL": "https://github.com/acme/widgets/pull/9"}


def test_updates_are_posted_for_the_task_id_with_the_url_and_key_from_configuration(ape):
    run_with(ape, pr_urls=(None, "https://github.com/acme/widgets/pull/9"))

    assert ape.clients == [("https://example.com/apetasks", "key-1")]
    assert {task_id for task_id, _, _ in ape.updates} == {"t1"}


def test_every_update_carries_a_utc_timestamp_with_z(ape):
    import re

    run_with(ape, pr_urls=(None, "https://github.com/acme/widgets/pull/9"))

    for _, _, payload in ape.updates:
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", payload["timestamp"])


def test_exit_0_without_an_open_pr_posts_errored_pr_not_found_but_still_exits_0(ape):
    code = run_with(ape, pr_urls=(None, None))

    assert code == EXIT_OK
    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == "PR_NOT_FOUND"
    assert ape.updates[1][2]["errorMessage"]


def test_an_idempotency_skip_posts_completed_with_the_existing_pr(ape):
    code = run_with(ape, pr_urls=("https://github.com/acme/widgets/pull/5",))

    assert code == EXIT_OK
    assert ape.statuses == ["STARTED", "COMPLETED"]
    assert ape.updates[1][2]["info"]["prURL"] == "https://github.com/acme/widgets/pull/5"


@pytest.mark.parametrize("run_exit, error_code", [(10, "NO_CHANGE"), (20, "TASK_FAILED"), (21, "VALIDATION_FAILED"), (40, "TIMEOUT"), (1, "TASK_FAILED")])
def test_a_non_zero_agent_exit_posts_errored_with_the_matching_code(ape, run_exit, error_code):
    run_with(ape, run_exit=run_exit)

    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == error_code
    assert ape.updates[1][2]["errorMessage"]


def test_the_agent_failure_message_names_the_exit_code(ape):
    run_with(ape, run_exit=20)

    assert ape.updates[1][2]["errorMessage"] == "The agent exited with code 20."


def test_a_missing_base_branch_posts_errored_with_the_branch_message(ape):
    from runner.git.gitops import BaseBranchNotFoundError

    code = run_with(ape, clone_error=BaseBranchNotFoundError("Base branch 'main' does not exist in x."))

    assert code == EXIT_TASK_FAILED
    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == "BASE_BRANCH_NOT_FOUND"
    assert ape.updates[1][2]["errorMessage"] == "Base branch 'main' does not exist in x."


def test_another_clone_error_posts_errored_infra_failure_with_the_exception_text_and_still_raises(ape):
    with pytest.raises(RuntimeError):
        run_with(ape, clone_error=RuntimeError("Failed to clone: network down"))

    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == "INFRA_FAILURE"
    assert ape.updates[1][2]["errorMessage"] == "Failed to clone: network down"


def test_a_task_file_that_cannot_be_resolved_posts_errored_infra_failure(ape):
    with pytest.raises(RuntimeError):
        run_with(ape, resolve_error=RuntimeError("no such object"))

    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == "INFRA_FAILURE"


def test_a_failed_skills_install_posts_errored_skills_install_failed(ape):
    from runner.util.skills import SkillsInstallError

    code = run_with(ape, install_skills=SkillsInstallError("npx exploded"))

    assert code == EXIT_INFRA_FAILURE
    assert ape.statuses == ["STARTED", "ERRORED"]
    assert ape.updates[1][2]["errorCode"] == "SKILLS_INSTALL_FAILED"
    assert "npx exploded" in ape.updates[1][2]["errorMessage"]


def test_started_is_posted_before_the_skills_install_the_resolution_and_the_clone(ape):
    order = []

    def install():
        order.append(("install_skills", list(ape.statuses)))

    run_with(ape, install_skills=install)

    assert order == [("install_skills", ["STARTED"])]


def test_started_is_posted_before_the_task_file_is_resolved(ape):
    seen = []

    def resolve_error(task_id):
        seen.append(list(ape.statuses))

        raise RuntimeError("stop here")

    with pytest.raises(RuntimeError):
        run_with(ape, resolve_error=resolve_error)

    assert seen == [["STARTED"]]


def test_a_missing_ape_tasks_url_aborts_the_run_without_posting_anything(ape, monkeypatch):
    monkeypatch.delenv("APE_TASKS_API_URL")

    with pytest.raises(RuntimeError):
        run_with(ape)

    assert ape.updates == []


def test_a_failure_before_started_posts_nothing(ape):
    from unittest.mock import patch

    from runner import main as runner_main

    with patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"):
        mock_claude.return_value.initialize.side_effect = RuntimeError("secret fetch failed")

        with pytest.raises(RuntimeError):
            runner_main.execute_task("t1")

    assert ape.updates == []


def test_an_empty_subscription_posts_nothing(ape):
    run_queued(FakeQueue(None), lambda task_id: EXIT_OK)

    assert ape.updates == []
    assert ape.clients == []


def test_a_malformed_message_posts_nothing(ape):
    queue = FakeQueue(FakeReceived("garbage"))

    run_queued(queue, lambda task_id: EXIT_OK)

    assert ape.updates == []


def test_a_failing_update_call_changes_neither_the_exit_code_nor_the_ack(ape):
    from unittest.mock import patch

    from runner import main as runner_main

    class FailingClient:
        def __init__(self, base_url, api_key):
            pass

        def post_update(self, *args, **kwargs):
            return False

    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    with patch.object(runner_main, "ApeTasksClient", FailingClient):
        code = run_with(ape, pr_urls=(None, "https://github.com/acme/widgets/pull/9"))

    assert code == EXIT_OK

    from runner.api.ape_tasks import ApeTasksClient
    import urllib.error

    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=urllib.error.URLError("down")), patch.object(runner_main, "ApeTasksClient", ApeTasksClient):
        code = run_with(ape, run_exit=20)
        queued_code = run_queued(queue, lambda task_id: run_with(ape, run_exit=20))

    assert code == 20
    assert queued_code == 20
    assert queue.acked == 1 and queue.nacked == 0


def test_the_guard_learns_the_task_id_and_client_once_started(ape):
    from runner.util.shutdown import SigtermGuard

    guard = SigtermGuard(None)

    run_with(ape, guard=guard)

    assert guard.task_id == "t1"
    assert guard.ape_tasks is ape
