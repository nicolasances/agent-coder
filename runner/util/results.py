
from runner.agent import AgentRunException, AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model import error_codes
from runner.model.exit_codes import EXIT_OK, EXIT_VALIDATION_FAILED, EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT, EXIT_SIGTERM
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError

EXIT_CODE_TO_ERROR_CODE = {
    EXIT_NO_CHANGE: error_codes.NO_CHANGE,
    EXIT_TASK_FAILED: error_codes.TASK_FAILED,
    EXIT_VALIDATION_FAILED: error_codes.VALIDATION_FAILED,
    EXIT_INFRA_FAILURE: error_codes.INFRA_FAILURE,
    EXIT_TIMEOUT: error_codes.TIMEOUT,
    EXIT_SIGTERM: error_codes.SIGTERM
}

class ApeReporter: 
    """Class that acts as a façade for Ape and is responsible for knowing what to report based on different scenarios."""

    def __init__(self, ape: ApeTasksClient): 
        self.ape = ape

    def report(self, agent_run_result: AgentRunResult): 
        """Reports back to Ape Tasks based on the agent run result."""

        task = agent_run_result.task

        if agent_run_result.exit_code == EXIT_OK: 
            if agent_run_result.pr: 
                self.ape.report_completed(task.task_id, task, agent_run_result.pr)
            else: 
                self.ape.report_errored(task.task_id, error_codes.PR_NOT_FOUND)
        else: 
            self.ape.report_errored(task.task_id, EXIT_CODE_TO_ERROR_CODE[agent_run_result.exit_code])


    def report_exception(self, task_id: str, exception: Exception | SystemExit): 
        """Reports back to Ape something, based on the type of exception"""

        if isinstance(exception, NothingToPullError): 
            return

        if isinstance(exception, SystemExit): 
            self.ape.report_errored(task_id, error_codes.SIGTERM, str(exception))
        elif isinstance(exception, AgentRunException):
            self.ape.report_errored(task_id, exception.error_code)
        else: 
            self.ape.report_errored(task_id, error_codes.TASK_FAILED)
        

        
