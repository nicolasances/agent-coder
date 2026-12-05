import json

from runner.exit_codes import EXIT_INFRA_FAILURE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT
from runner.main import run_local, run_queued


class FakeReceived:
    def __init__(self, data: str):
        self.data = data


class FakeQueue:
    def __init__(self, received: FakeReceived | None):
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


def test_the_correlation_id_of_the_message_is_logged_with_the_task_id(capsys):
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    run_queued(queue, lambda task_id: EXIT_OK)

    out = capsys.readouterr().out
    assert "t1" in out and "cid-1" in out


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


# --- Skills are installed before anything else runs (docs/features/skills-at-startup.md) ---

def test_execute_task_exits_30_and_never_starts_the_agent_when_skills_install_fails():
    from unittest.mock import patch

    from runner import main as runner_main
    from runner.skills import SkillsInstallError

    with patch.object(runner_main, "install_skills", side_effect=SkillsInstallError("boom")), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "resolve_task") as mock_resolve_task, patch.object(runner_main, "GitOps") as mock_git_ops:
        exit_code = runner_main.execute_task("t1")

    assert exit_code == EXIT_INFRA_FAILURE
    mock_claude.assert_not_called()
    mock_resolve_task.assert_not_called()
    mock_git_ops.assert_not_called()


def test_execute_task_installs_skills_before_running_the_harness():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    calls = []
    harness = MagicMock()
    harness.run_task.side_effect = lambda *a, **k: calls.append("run_task") or 0

    with patch.object(runner_main, "install_skills", side_effect=lambda: calls.append("install_skills")), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity"):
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
    harness.secrets = {"coding-agent-gh-token": "tok-123"}
    harness.run_task.return_value = 0
    identity = GitIdentity(name="The Octocat", email="octo@example.com")

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner") as mock_gh_runner, patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity", return_value=identity) as mock_lookup:
        mock_claude.return_value.initialize.return_value = harness

        runner_main.execute_task("t1")

    mock_gh_runner.assert_any_call("tok-123")
    mock_lookup.assert_called_once_with(mock_gh_runner.return_value)
    assert harness.git_identity == identity


def test_a_failed_identity_lookup_is_an_infra_failure_and_the_agent_never_starts():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity", side_effect=RuntimeError("HTTP 401")):
        mock_claude.return_value.initialize.return_value = harness

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_INFRA_FAILURE
    harness.run_task.assert_not_called()


def test_a_failed_identity_lookup_from_the_queue_is_nacked_for_retry():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123"}
    queue = FakeQueue(FakeReceived(toto_envelope("t1")))

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps"), patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity", side_effect=RuntimeError("HTTP 401")):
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
    harness.secrets = {"coding-agent-gh-token": "tok-123"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity"):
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
    harness.secrets = {"coding-agent-gh-token": "tok-123"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = BaseBranchNotFoundError("nope")

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_TASK_FAILED


def test_any_other_clone_error_stays_an_infra_failure():
    from unittest.mock import MagicMock, patch

    from runner import main as runner_main

    harness = MagicMock()
    harness.secrets = {"coding-agent-gh-token": "tok-123"}

    with patch.object(runner_main, "install_skills"), patch.object(runner_main, "Claude") as mock_claude, patch.object(runner_main, "harness_init"), patch.object(runner_main, "resolve_task"), patch.object(runner_main, "GitOps") as mock_git_ops, patch.object(runner_main, "gh_runner"), patch.object(runner_main, "open_pr_exists_for_issue", return_value=False), patch.object(runner_main, "lookup_git_identity"):
        mock_claude.return_value.initialize.return_value = harness
        mock_git_ops.return_value.clone_repo.side_effect = RuntimeError("Failed to clone: network down")

        exit_code = run_local("t1", runner_main.execute_task)

    assert exit_code == EXIT_INFRA_FAILURE
