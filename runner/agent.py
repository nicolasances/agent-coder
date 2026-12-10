
import os

from runner.model.task import TaskSpec
from runner.model.exit_codes import EXIT_OK, EXIT_PR_NOT_FOUND, map_harness_exit
from runner.git.gitops import GitOps
from runner.api.storage.agent_data import TaskDataStorage
from runner.harness.claude import Claude
from runner.harness.harness import HarnessInit

class AgentRunResult:

    def __init__(self, exit_code: int, task: TaskSpec, pr: str | None = None):
        self.exit_code = exit_code
        self.pr = pr
        self.task = task

class Agent: 

    def __init__(self, agent_name: str, task_id: str, timeout_seconds: int): 

        self.agent_name = agent_name
        self.timeout_seconds = timeout_seconds
        self.task_id = task_id
        self.harness = None

        self.task_data_storage = TaskDataStorage(agent_name=agent_name, task_id=task_id)

    def run(self) -> AgentRunResult: 

        pr = None

        task = self.task_data_storage.get_task()

        git = GitOps(repoURL=task.repo_url, branch=task.base_branch)
        
        self.harness = Claude().initialize(HarnessInit(self.task_data_storage, git))
    
        # Idempotency: a redelivered message must not start a second 3 hour run for the same issue
        existing_pr = git.find_open_pr_url_for_issue(task.issue_url)

        if existing_pr:
            print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
            return AgentRunResult(EXIT_OK, task, existing_pr)

        git.clone_repo()

        # Run the harness on the task
        harness_exit_code = self.harness.run_task(task, workdir=git.local_path, timeout_seconds=self.timeout_seconds)

        exit_code = map_harness_exit(harness_exit_code)

        # A successful run must have left an open PR behind
        if exit_code == EXIT_OK:
            pr = git.find_open_pr_url_for_issue(task.issue_url)

            if not pr:
                exit_code = EXIT_PR_NOT_FOUND

        return AgentRunResult(exit_code, task, pr)

    def stop(self): 
        if self.harness: 
            self.harness.stop()
