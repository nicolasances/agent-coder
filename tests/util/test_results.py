
from runner.agent import AgentRunException, AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model import error_codes
from runner.model.exit_codes import EXIT_OK, EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT, EXIT_SIGTERM
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import NothingToPullError
from runner.util.results import ApeReporter


class ApeClientMock(ApeTasksClient): 
    def __init__(self): 
        self.reported_start = False
        self.reported_error = False
        self.reported_complete = False

    def report_started(self, task_id: str) -> None:
        self.reported_start = True
        self.task_id = task_id

    def report_errored(self, task_id: str, error_code: str, message: str | None = None, **kwargs) -> None:
        self.reported_error = True
        self.task_id = task_id 
        self.error_code = error_code
        self.message = message 

    def report_completed(self, task_id: str, task: TaskSpec, pr_url: str) -> None:
        self.reported_complete = True
        self.task_id = task_id 
        self.task = task
        self.pr_url = pr_url

def mock_ape_client() -> ApeClientMock: 
    return ApeClientMock()

def mock_task() -> TaskSpec: 
    return TaskSpec("123", "https://github.com/puz/bla", "https://github.com/puz/bla/issues/2", "main")

# ------------------------------------------------------------------------------------------------------
# TESTS
# ------------------------------------------------------------------------------------------------------

def test_report_ok_when_exit_ok():
    """When the ApeReporter gets an EXIT_OK with a PR, we should report the task is completed"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_OK, mock_task(), "pr123"))

    assert(ape.reported_complete == True)

def test_report_ko_when_exit_ok_with_no_pr(): 
    """When the ApeReporter gets an EXIT_OK with no PR, we should report the task is errored"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_OK, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.PR_NOT_FOUND)

def test_report_ko_when_no_change_needed(): 
    """When we EXIT_NO_CHANGE, we report error"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_NO_CHANGE, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.NO_CHANGE)

def test_report_ko_when_task_failed(): 
    """When we EXIT_TASK_FAILED, we report failure"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_TASK_FAILED, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.TASK_FAILED)

def test_report_ko_when_infra_failed(): 
    """When we EXIT_INFRA_FAILURE, we report failure"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_INFRA_FAILURE, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.INFRA_FAILURE)

def test_report_ko_when_sigterm(): 
    """When we EXIT_SIGTERM, we report failure"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_SIGTERM, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.SIGTERM)

def test_report_ko_when_timeout(): 
    """When we EXIT_TIMEOUT, we report failure"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report(AgentRunResult(EXIT_TIMEOUT, mock_task()))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.TIMEOUT)

def test_ex_nothing_to_pull_reports_nothing():
    """A NothingToPullError should not report anything to Ape"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report_exception(mock_task().task_id, NothingToPullError())

    assert(ape.reported_complete == False)
    assert(ape.reported_error == False)
    assert(ape.reported_start == False)

def test_ex_agent_run_exception_reports_error():
    """A AgentRunException should report an error, propagating the error code"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report_exception(mock_task().task_id, AgentRunException(error_codes.BASE_BRANCH_NOT_FOUND))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.BASE_BRANCH_NOT_FOUND)

    reporter.report_exception(mock_task().task_id, AgentRunException(error_codes.TASK_FAILED))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.TASK_FAILED)

def test_ex_sigterm_reports_error():
    """A SystemExit should report an error, with code SIGTERM"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report_exception(mock_task().task_id, SystemExit(""))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.SIGTERM)

def text_ex_generic_exception_report_failure():
    """A Exception should report an error, with code INFRA_FAILURE"""
    ape = mock_ape_client()
    reporter = ApeReporter(ape)

    reporter.report_exception(mock_task().task_id, Exception(""))

    assert(ape.reported_complete == False)
    assert(ape.reported_error == True)
    assert(ape.error_code == error_codes.INFRA_FAILURE)


