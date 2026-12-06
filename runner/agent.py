
import os

from runner.harness.harness import Harness
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.api.ape_tasks import ApeTasksClient
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.model import error_codes
from runner.git.gitops import BaseBranchNotFoundError, GitOps

class OpenPRAlreadyExistError(Exception): 
    """An open PR Already exists for the task"""
    def __init__(self, existing_pr: str): 
        super().__init__(f"An open PR already exists: {existing_pr}")
        self.existing_pr = existing_pr

class AgentRunResult:

    def __init__(self, exit_code: int, pr: str | None = None, error_code: str | None = None):
        self.exit_code = exit_code
        self.pr = pr
        self.error_code = error_code

class Agent: 

    def __init__(self, harness: Harness, task: TaskSpec, git: GitOps, timeout_seconds: int): 

        self.harness = harness
        self.timeout_seconds = timeout_seconds
        self.task = task
        self.git = git
        
    def run(self, task: TaskSpec) -> AgentRunResult: 

        ape = ApeTasksClient()
        pr = None

        try: 
            # Idempotency: a redelivered message must not start a second 3 hour run for the same issue
            existing_pr = self.git.find_open_pr_url_for_issue(task.issue_url)

            if existing_pr:
                raise OpenPRAlreadyExistError(existing_pr=existing_pr)

            # Clone the repo
            self.git.clone_repo()

            # Run the harness on the task
            harness_exit_code = self.harness.run_task(task, workdir=self.git.local_path, timeout_seconds=self.timeout_seconds)

            exit_code = map_harness_exit(harness_exit_code)

            # Report the outcome
            if exit_code == EXIT_OK:
                pr = self.git.find_open_pr_url_for_issue(task.issue_url)

            return AgentRunResult(exit_code, pr)
            
        except BaseBranchNotFoundError as e:
            # A missing base branch cannot fix itself: fail the task (ack) instead of retrying for a day
            print(e, flush=True)
            return AgentRunResult(EXIT_TASK_FAILED, error_code=error_codes.BASE_BRANCH_NOT_FOUND)

