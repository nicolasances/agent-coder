import pytest

from runner.agent import AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.api.storage.agent_data import TaskSpecParsingError
from runner.git.gitops import BaseBranchNotFoundError
from runner.model.exit_codes import EXIT_CODES, EXIT_OK, EXIT_PR_NOT_FOUND, EXIT_TASK_FAILED, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_SIGTERM
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.util.results import ApeReporter
from runner.util.skills import SkillsInstallError


class ApeClientMock(ApeTasksClient): 
    def __init__(self): 
        self.reported_start = False
        self.reported_error = False
        self.reported_complete = False

    def report_started(self, task_id: str) -> None:
        self.reported_start = True
        self.task_id = task_id

    def report_errored(self, task_id: str, exit_code: int, message: str | None = None, **kwargs) -> None:
        self.reported_error = True
        self.task_id = task_id 
        self.exit_code = exit_code
        self.message = message 

    def report_completed(self, task_id: str, task: TaskSpec, pr_url: str) -> None:
        self.reported_complete = True
        self.task_id = task_id 
        self.task = task
        self.pr_url = pr_url

def mock_task() -> TaskSpec: 
    return TaskSpec("123", "https://github.com/puz/bla", "https://github.com/puz/bla/issues/2", "main")

# ------------------------------------------------------------------------------------------------------
# TESTS report()
# ------------------------------------------------------------------------------------------------------

def test_report_completed_when_exit_ok():
    ape = ApeClientMock()

    ApeReporter(ape).report(AgentRunResult(EXIT_OK, mock_task(), "pr123"))

    assert(ape.reported_complete == True)
    assert(ape.reported_error == False)

@pytest.mark.parametrize("exit_code", [code for code in EXIT_CODES if code != EXIT_OK])
def test_report_errored_with_the_exit_code_when_not_ok(exit_code):
    ape = ApeClientMock()

    ApeReporter(ape).report(AgentRunResult(exit_code, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.exit_code == exit_code)
    assert(ape.message is None)

# ------------------------------------------------------------------------------------------------------
# TESTS report_exception()
# ------------------------------------------------------------------------------------------------------

def test_ex_nothing_to_pull_reports_nothing():
    ape = ApeClientMock()

    ApeReporter(ape).report_exception("", NothingToPullError())

    assert(ape.reported_complete == False)
    assert(ape.reported_error == False)

def test_ex_malformed_message_reports_nothing_as_there_is_no_task_id():
    """Drift: used to post TASK_FAILED to /tasks//updates"""
    ape = ApeClientMock()

    ApeReporter(ape).report_exception("", MalformedMessageError("bad envelope"))

    assert(ape.reported_error == False)

def test_ex_without_task_id_reports_nothing_whatever_the_code():
    ape = ApeClientMock()

    ApeReporter(ape).report_exception("", Exception("boom"))

    assert(ape.reported_error == False)

@pytest.mark.parametrize("exception, exit_code", [
    (TaskSpecParsingError("bad spec"), EXIT_MALFORMED_TASK),
    (BaseBranchNotFoundError("no such branch"), EXIT_BASE_BRANCH_NOT_FOUND),
    (SkillsInstallError("npx failed"), EXIT_SKILLS_INSTALL_FAILED),
    (Exception("boom"), EXIT_INFRA_FAILURE),
])
def test_ex_reports_the_exit_code_of_the_exception(exception, exit_code):
    """Drift: the catch-all used to be reported as TASK_FAILED while it exits 30, SkillsInstallError was never reported as such"""
    ape = ApeClientMock()

    ApeReporter(ape).report_exception(mock_task().task_id, exception)

    assert(ape.reported_error == True)
    assert(ape.exit_code == exit_code)

def test_ex_sends_the_exception_text_as_error_message():
    ape = ApeClientMock()

    ApeReporter(ape).report_exception(mock_task().task_id, BaseBranchNotFoundError("Base branch 'dev' does not exist"))

    assert(ape.message == "Base branch 'dev' does not exist")

def test_ex_without_text_sends_no_message_so_the_fixed_one_is_used():
    ape = ApeClientMock()

    ApeReporter(ape).report_exception(mock_task().task_id, TaskSpecParsingError())

    assert(ape.message is None)

def test_ex_sigterm_reports_sigterm_with_the_fixed_message():
    """The text of a SystemExit is its exit status ('143'), not a message"""
    ape = ApeClientMock()

    ApeReporter(ape).report_exception(mock_task().task_id, SystemExit(EXIT_SIGTERM))

    assert(ape.exit_code == EXIT_SIGTERM)
    assert(ape.message is None)
