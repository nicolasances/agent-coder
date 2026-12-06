
from runner.agent import AgentRunException, AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model import error_codes
from runner.model.exit_codes import EXIT_OK, EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT, EXIT_SIGTERM, EXIT_VALIDATION_FAILED
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.ack import QueueAcker
from runner.util.results import ApeReporter


class QueueMock(TaskQueue): 
    def __init__(self): 
        self.nacked = False
        self.acked = False

    def nack(self) -> None:
        self.nacked = True

    def ack(self) -> None: 
        self.acked = True

def mock_task() -> TaskSpec: 
    return TaskSpec("123", "https://github.com/puz/bla", "https://github.com/puz/bla/issues/2", "main")

# ------------------------------------------------------------------------------------------------------
# TESTS ack_or_nack()
# ------------------------------------------------------------------------------------------------------

def test_exit_ok_should_ack():
    """EXIT_OK should give an ack"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_OK, mock_task(), "pr123"))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_infra_failure_should_nack():
    """EXIT_INFRA_FAILURE should give a nack: worth retrying, might be temporary"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_INFRA_FAILURE, mock_task()))

    assert(queue.acked is False)
    assert(queue.nacked is True)

def test_no_change_should_ack():
    """EXIT_NO_CHANGE should give an ack"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_NO_CHANGE, mock_task()))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_task_failed_should_ack_whatever_the_error_code():
    """The exit code alone decides: EXIT_TASK_FAILED acks, even if the result carries error code INFRA_FAILURE"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_TASK_FAILED, mock_task(), error_code=error_codes.INFRA_FAILURE))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_validation_failed_should_ack():
    """EXIT_VALIDATION_FAILED should ack: retrying would most likely produce the same result"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_VALIDATION_FAILED, mock_task()))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_task_failed_non_infra_reasons_should_ack():
    """EXIT_TASK_FAILED should ack: not worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_TASK_FAILED, mock_task(), error_code=error_codes.BASE_BRANCH_NOT_FOUND))

    assert(queue.acked is True)
    assert(queue.nacked is False)

    acker.ack_or_nack(AgentRunResult(EXIT_TASK_FAILED, mock_task(), error_code=error_codes.MALFORMED_TASK))

    assert(queue.acked is True)
    assert(queue.nacked is False)

    acker.ack_or_nack(AgentRunResult(EXIT_TASK_FAILED, mock_task(), error_code=error_codes.NO_CHANGE))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_timeout_should_ack():
    """EXIT_TIMEOUT should ack to avoid infinite loop of timeouts and token spend"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_TIMEOUT, mock_task()))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_sigterm_should_nack():
    """EXIT_SIGTERM should nack: pod killed unexpectedly - worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(EXIT_SIGTERM, mock_task()))

    assert(queue.acked is False)
    assert(queue.nacked is True)


# ------------------------------------------------------------------------------------------------------
# TESTS ack_or_nack_exception()
# ------------------------------------------------------------------------------------------------------
def test_system_exit_should_nack():
    """SystemExit is a SIGTERM and should nack: pod killed unexpectedly - worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(SystemExit(""))

    assert(queue.acked is False)
    assert(queue.nacked is True)

def test_malformed_error_should_ack():
    """MalformedMessageError is a queue problem: should ack cause can't be fixed"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(MalformedMessageError(""))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_nothing_to_pull_error_should_not_do_anything():
    """NothingToPullError means queue is empty"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(NothingToPullError(""))

    assert(queue.acked is False)
    assert(queue.nacked is False)

def test_agent_exception_infra_should_nack():
    """AgentRunException with error code INFRA_FAILURE should nack - worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(AgentRunException(error_codes.INFRA_FAILURE))

    assert(queue.acked is False)
    assert(queue.nacked is True)

def test_agent_exception_other_errors_should_ack():
    """AgentRunException with error code <> INFRA_FAILURE should ack - not fixable, most likely"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(AgentRunException(error_codes.TASK_FAILED))

    assert(queue.acked is True)
    assert(queue.nacked is False)

    acker.ack_or_nack_exception(AgentRunException(error_codes.SKILLS_INSTALL_FAILED))

    assert(queue.acked is True)
    assert(queue.nacked is False)

    acker.ack_or_nack_exception(AgentRunException(error_codes.TIMEOUT))

    assert(queue.acked is True)
    assert(queue.nacked is False)

    acker.ack_or_nack_exception(AgentRunException(error_codes.BASE_BRANCH_NOT_FOUND))

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_generic_exception_should_nack():
    """Any other exception (secrets, GCS, gh, harness, ...) is an infra failure: nack, worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(Exception("Secret Manager unavailable"))

    assert(queue.acked is False)
    assert(queue.nacked is True)

def test_runtime_error_should_nack():
    """A RuntimeError (e.g. a failed gh call) is an infra failure: nack, worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(RuntimeError("gh pr list failed with exit code 1"))

    assert(queue.acked is False)
    assert(queue.nacked is True)
