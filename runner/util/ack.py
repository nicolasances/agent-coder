from runner.agent import AgentRunResult
from runner.model.exit_codes import exit_code_info
from runner.outcome import exit_code_from_exception
from runner.pubsub.task_queue import NothingToPullError, TaskQueue

class QueueAcker:
    """Decides when to ack or nack messages. The exit code alone decides, through its entry in the exit code table."""

    def __init__(self, queue: TaskQueue):
        self.queue = queue

    def ack_or_nack(self, agent_run_result: AgentRunResult):

        self._ack_or_nack_exit_code(agent_run_result.exit_code)

    def ack_or_nack_exception(self, exception: Exception | SystemExit):

        # Nothing was pulled: there is no message to settle.
        if isinstance(exception, NothingToPullError):
            return

        self._ack_or_nack_exit_code(exit_code_from_exception(exception))

    def _ack_or_nack_exit_code(self, exit_code: int):

        if exit_code_info(exit_code).nack:
            self.queue.nack()
        else:
            self.queue.ack()
