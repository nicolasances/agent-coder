
import os

from runner.model.task import TaskSpec
from runner.model.exit_codes import EXIT_OK, EXIT_PR_NOT_FOUND, map_harness_exit
from runner.git.gitops import GitOps
from runner.api.storage.agent_data import TaskDataStorage
from runner.events.stream import EventStream
from runner.model.agent_event import LEVEL_INFO
from runner.harness.claude import Claude
from runner.harness.harness import HarnessInit
from runner.outcome import exception_message

# How long the end of a run waits for the event stream to be sent, before the final status update.
# Shorter on SIGTERM, so that the flush and the ERRORED update fit in Kubernetes' termination grace period.
STREAM_FLUSH_SECONDS = 10
SIGTERM_STREAM_FLUSH_SECONDS = 3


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
        self.events = EventStream(task_id)

        self.task_data_storage = TaskDataStorage(agent_name=agent_name, task_id=task_id)

    def run(self) -> AgentRunResult: 

        try: 
            pr = None

            self.harness = Claude()

            self.events.start()

            self.events.run_started(self.agent_name, self.harness.name, self.harness.resolved_model())

            task = self.task_data_storage.get_task()

            git = GitOps(repoURL=task.repo_url, branch=task.base_branch)
            
            self.harness.initialize(HarnessInit(self.task_data_storage, git))
        
            # Idempotency: a redelivered message must not start a second 3 hour run for the same issue
            existing_pr = git.find_open_pr_url_for_issue(task.issue_url)

            if existing_pr:
                print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
                self.events.notice(LEVEL_INFO, f"An open PR already exists for {task.issue_url}: the agent is not run.")
                return AgentRunResult(EXIT_OK, task, existing_pr)

            git.clone_repo()

            # Run the harness on the task
            harness_exit_code = self.harness.run_task(task, self.events, workdir=git.local_path, timeout_seconds=self.timeout_seconds)

            exit_code = map_harness_exit(harness_exit_code)

            # A successful run must have left an open PR behind
            if exit_code == EXIT_OK:
                pr = git.find_open_pr_url_for_issue(task.issue_url)

                if not pr:
                    exit_code = EXIT_PR_NOT_FOUND
            
            self._end_stream(self.events, exit_code, None, STREAM_FLUSH_SECONDS)

            return AgentRunResult(exit_code, task, pr)
        
        except Exception as e: 
            self._end_stream(self.events, exit_code, exception_message(e), STREAM_FLUSH_SECONDS)
            raise e
        except SystemExit as e: 
            self._end_stream(self.events, exit_code, exception_message(e), SIGTERM_STREAM_FLUSH_SECONDS)
            raise e

    def stop(self): 
        if self.harness: 
            self.harness.stop()


    @staticmethod
    def _end_stream(stream: EventStream | None, exit_code: int, message: str | None, flush_seconds: float) -> None:
        """End the run's event stream and send what is left of it. Nothing to end if the run never got a task."""

        if stream is None:
            return

        stream.run_ended(exit_code, message)
        stream.close(flush_seconds)