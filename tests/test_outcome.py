from runner.git.gitops import BaseBranchNotFoundError
from runner.api.storage.agent_data import TaskSpecParsingError
from runner.model.exit_codes import EXIT_OK, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE, EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_SIGTERM
from runner.outcome import exit_code_from_exception
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.util.skills import SkillsInstallError


def test_system_exit_is_sigterm():
    assert exit_code_from_exception(SystemExit(143)) == EXIT_SIGTERM

def test_nothing_to_pull_is_ok():
    assert exit_code_from_exception(NothingToPullError()) == EXIT_OK

def test_malformed_message_is_malformed_message():
    assert exit_code_from_exception(MalformedMessageError()) == EXIT_MALFORMED_MESSAGE

def test_task_spec_parsing_error_is_malformed_task():
    assert exit_code_from_exception(TaskSpecParsingError()) == EXIT_MALFORMED_TASK

def test_base_branch_not_found_is_base_branch_not_found():
    assert exit_code_from_exception(BaseBranchNotFoundError("no such branch")) == EXIT_BASE_BRANCH_NOT_FOUND

def test_skills_install_error_is_skills_install_failed():
    assert exit_code_from_exception(SkillsInstallError("npx failed")) == EXIT_SKILLS_INSTALL_FAILED

def test_unexpected_exception_is_infra_failure():
    assert exit_code_from_exception(Exception("boom")) == EXIT_INFRA_FAILURE
    assert exit_code_from_exception(RuntimeError("gh failed")) == EXIT_INFRA_FAILURE
