
from runner.agent import AgentRunException, AgentRunResult
from runner.model import error_codes
from runner.pubsub.task_queue import NothingToPullError, TaskQueue
from runner.model.exit_codes import EXIT_OK, EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT, EXIT_SIGTERM

class QueueAcker: 
    """Decides when to ack or nack messages based on scenario"""

    def __init__(self, queue: TaskQueue): 
        self.queue = queue

    def ack_or_nack(self, agent_run_result: AgentRunResult):

        if agent_run_result.exit_code == EXIT_OK: 
            self.queue.ack()
        elif agent_run_result.exit_code == EXIT_INFRA_FAILURE: 
            self.queue.nack()
        elif agent_run_result.exit_code == EXIT_SIGTERM: 
            self.queue.nack()
        elif agent_run_result.error_code == error_codes.INFRA_FAILURE: 
            self.queue.nack()
        else:
            self.queue.ack()

    def ack_or_nack_exception(self, exception: Exception | SystemExit): 

        if isinstance(exception, SystemExit): 
            self.queue.nack()
        elif isinstance(exception, AgentRunException): 
            if exception.error_code == error_codes.INFRA_FAILURE: 
                self.queue.nack()
            else: 
                self.queue.ack()
        elif isinstance(exception, NothingToPullError): 
            pass
        else: 
            self.queue.ack()