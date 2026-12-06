
from runner.agent import AgentRunResult
from runner.api.ape_tasks import ApeTasksClient
from runner.model import error_codes
from runner.model.exit_codes import EXIT_OK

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


