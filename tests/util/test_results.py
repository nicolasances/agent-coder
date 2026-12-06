
from runner.agent import AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model import error_codes
from runner.model.exit_codes import EXIT_OK
from runner.model.task import TaskSpec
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
    