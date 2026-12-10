from runner.agent import AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model.exit_codes import EXIT_OK
from runner.outcome import exit_code_from_exception

class ApeReporter: 
    """Class that acts as a façade for Ape and is responsible for knowing what to report based on different scenarios."""

    def __init__(self, ape: ApeTasksClient): 
        self.ape = ape

    def report(self, agent_run_result: AgentRunResult): 
        """Reports back to Ape Tasks based on the agent run result."""

        task = agent_run_result.task

        if agent_run_result.exit_code == EXIT_OK: 
            self.ape.report_completed(task.task_id, task, agent_run_result.pr)
        else: 
            self.ape.report_errored(task.task_id, agent_run_result.exit_code)

    def report_exception(self, task_id: str, exception: Exception | SystemExit): 
        """Reports the exit code of the exception to Ape. Nothing is reported when there is no task id."""

        if not task_id: 
            return

        # The argument of a SystemExit is an exit status, not a message
        message = None if isinstance(exception, SystemExit) else str(exception) or None

        self.ape.report_errored(task_id, exit_code_from_exception(exception), message)
