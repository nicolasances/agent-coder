
from runner.agent import AgentRunResult
from runner.pubsub.task_queue import NothingToPullError, TaskQueue
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_SIGTERM, exit_code_from_exception

# The only outcomes worth redelivering: both interrupt a run that may succeed on retry.
NACK_EXIT_CODES = {EXIT_INFRA_FAILURE, EXIT_SIGTERM}

class QueueAcker:
    """Decides when to ack or nack messages. The exit code alone decides: nack the retryable ones, ack the rest."""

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

        if exit_code in NACK_EXIT_CODES:
            self.queue.nack()
        else:
            self.queue.ack()
