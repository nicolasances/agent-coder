
import os

from runner.harness.harness import Harness
from runner.model.task import TaskSpec
from runner.api.ape_tasks import ApeTasksClient
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.model import error_codes
from runner.git.gitops import BaseBranchNotFoundError, GitOps
from runner.api.storage.agent_data import TaskDataStorage, TaskSpecParsingError
from runner.harness.claude import Claude
from runner.harness.harness import HarnessInit

class AgentRunResult:

    def __init__(self, exit_code: int, task: TaskSpec, pr: str | None = None, error_code: str | None = None):
        self.exit_code = exit_code
        self.pr = pr
        self.error_code = error_code
        self.task = task

class AgentRunException(Exception): 

    def __init__(self, error_code: str): 
        super().__init__()
        self.error_code = error_code

class Agent: 

    def __init__(self, agent_name: str, task_id: str, timeout_seconds: int): 

        self.agent_name = agent_name
        self.timeout_seconds = timeout_seconds
        self.task_id = task_id
        self.harness = None

        self.task_data_storage = TaskDataStorage(agent_name=agent_name, task_id=task_id)

    def run(self) -> AgentRunResult: 

        pr = None

        task = self.get_task()

        git = GitOps(repoURL=task.repo_url, branch=task.base_branch)
        
        self.harness = Claude().initialize(HarnessInit(self.task_data_storage, git))
    
        # Idempotency: a redelivered message must not start a second 3 hour run for the same issue
        existing_pr = git.find_open_pr_url_for_issue(task.issue_url)

        if existing_pr:
            print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
            return AgentRunResult(EXIT_OK, task, existing_pr)

        self.clone_repo(git)

        # Run the harness on the task
        harness_exit_code = self.harness.run_task(task, workdir=git.local_path, timeout_seconds=self.timeout_seconds)

        exit_code = map_harness_exit(harness_exit_code)

        # Report the outcome
        if exit_code == EXIT_OK:
            pr = git.find_open_pr_url_for_issue(task.issue_url)

        return AgentRunResult(exit_code, task, pr)

    def stop(self): 
        if self.harness: 
            self.harness.stop()

    def get_task(self) -> TaskSpec: 
        try: 
            return self.task_data_storage.get_task()
        except TaskSpecParsingError as e: 
            raise AgentRunException(error_codes.MALFORMED_TASK)

    def clone_repo(self, git: GitOps): 
        try: 
            git.clone_repo() 
        except BaseBranchNotFoundError as e: 
            print(e, flush=True)
            raise AgentRunException(error_codes.BASE_BRANCH_NOT_FOUND)
        except Exception as e: 
            print(e, flush=True)
            raise AgentRunException(error_codes.INFRA_FAILURE)