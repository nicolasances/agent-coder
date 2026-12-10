import pytest

from runner.agent import AgentRunResult
from runner.api.storage.agent_data import TaskSpecParsingError
from runner.git.gitops import BaseBranchNotFoundError
from runner.model.exit_codes import EXIT_CODES, EXIT_OK, EXIT_NO_CHANGE, EXIT_PR_NOT_FOUND, EXIT_TASK_FAILED, EXIT_VALIDATION_FAILED, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE, EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_TIMEOUT, EXIT_SIGTERM
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.ack import QueueAcker
from runner.util.skills import SkillsInstallError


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

ACKED_EXIT_CODES = [EXIT_OK, EXIT_NO_CHANGE, EXIT_PR_NOT_FOUND, EXIT_TASK_FAILED, EXIT_VALIDATION_FAILED, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE, EXIT_TIMEOUT]
NACKED_EXIT_CODES = [EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_SIGTERM]

# ------------------------------------------------------------------------------------------------------
# TESTS ack_or_nack()
# ------------------------------------------------------------------------------------------------------

def test_every_exit_code_is_covered_by_these_tests():
    assert set(ACKED_EXIT_CODES + NACKED_EXIT_CODES) == set(EXIT_CODES)

@pytest.mark.parametrize("exit_code", ACKED_EXIT_CODES)
def test_exit_code_should_ack(exit_code):
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(exit_code, mock_task()))

    assert(queue.acked is True)
    assert(queue.nacked is False)

@pytest.mark.parametrize("exit_code", NACKED_EXIT_CODES)
def test_exit_code_should_nack(exit_code):
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack(AgentRunResult(exit_code, mock_task()))

    assert(queue.acked is False)
    assert(queue.nacked is True)

# ------------------------------------------------------------------------------------------------------
# TESTS ack_or_nack_exception()
# ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("exception", [SystemExit(143), SkillsInstallError("npx failed"), Exception("Secret Manager unavailable"), RuntimeError("gh pr list failed")])
def test_exception_should_nack(exception):
    """SIGTERM, skills install failures and unexpected exceptions are worth retrying"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(exception)

    assert(queue.acked is False)
    assert(queue.nacked is True)

@pytest.mark.parametrize("exception", [MalformedMessageError("bad"), TaskSpecParsingError(), BaseBranchNotFoundError("no such branch")])
def test_exception_should_ack(exception):
    """Permanent failures: a retry can't fix them"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(exception)

    assert(queue.acked is True)
    assert(queue.nacked is False)

def test_nothing_to_pull_error_should_not_do_anything():
    """NothingToPullError means queue is empty"""
    queue = QueueMock()
    acker = QueueAcker(queue)

    acker.ack_or_nack_exception(NothingToPullError(""))

    assert(queue.acked is False)
    assert(queue.nacked is False)
