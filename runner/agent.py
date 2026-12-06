
import os

from runner.harness.harness import Harness
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.api.ape_tasks import ApeTasksClient
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.model import error_codes
from runner.git.gitops import BaseBranchNotFoundError, GitOps

SECRET_NAME_APE_API_KEY = "agent-coder-ape-api-key"
EXIT_CODE_TO_ERROR_CODE = {
    EXIT_NO_CHANGE: error_codes.NO_CHANGE,
    EXIT_TASK_FAILED: error_codes.TASK_FAILED,
    EXIT_VALIDATION_FAILED: error_codes.VALIDATION_FAILED,
    EXIT_INFRA_FAILURE: error_codes.INFRA_FAILURE,
    EXIT_TIMEOUT: error_codes.TIMEOUT,
}

class Agent: 

    def __init__(self, harness: Harness, task: TaskSpec, timeout_seconds: int): 

        self.harness = harness
        self.timeout_seconds = timeout_seconds
        self.task = task
        
        self.ape = ApeTasksClient()
        self.git = GitOps(repoURL=self.task.repo_url, branch=self.task.base_branch)


    def run(self, task: TaskSpec) -> int: 

        try: 
            self.ape.report_started(task.task_id)

            # Idempotency: a redelivered message must not start a second 3 hour run for the same issue
            existing_pr_url = self.git.find_open_pr_url_for_issue(task.issue_url)

            if existing_pr_url:
                print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
                self.ape.report_completed(task.task_id, task, existing_pr_url)
                return EXIT_OK

            # Initialize the harness and set the git identity for commits
            self.harness.git_identity = self.git.lookup_git_identity()

            # 6. Clone the repo
            self.git.clone_repo()

            # 7. Build and run the command in the cloned repo, tracing every stdout line to GCS
            harness_exist_code = self.harness.run_task(task, workdir=self.git.local_path, timeout_seconds=self.timeout_seconds)

            exit_code = map_harness_exit(harness_exist_code)

            # 8. Report the outcome
            if exit_code == EXIT_OK:
                pr_url = self.git.find_open_pr_url_for_issue(task.issue_url)

                if pr_url:
                    self.ape.report_completed(task.task_id, task, pr_url)
                else:
                    self.ape.report_errored(task.task_id, error_codes.PR_NOT_FOUND)

            elif exit_code == EXIT_TASK_FAILED:
                self.ape.report_errored(task.task_id, error_codes.TASK_FAILED, f"The agent exited with code {exit_code}.")

            else:
                self.ape.report_errored(task.task_id, EXIT_CODE_TO_ERROR_CODE[exit_code])

            return exit_code
            
        except BaseBranchNotFoundError as e:
            # A missing base branch cannot fix itself: fail the task (ack) instead of retrying for a day
            print(e, flush=True)
            self.ape.report_errored(task.task_id, error_codes.BASE_BRANCH_NOT_FOUND, str(e))
            return EXIT_TASK_FAILED

        except MalformedMessageError as e:
            return EXIT_TASK_FAILED
        
        except NothingToPullError as e:
            return EXIT_OK

        except Exception as e:
            print(f"Infra failure while running task '{task.task_id}': {e}", flush=True)
            self.ape.report_errored(task.task_id, error_codes.INFRA_FAILURE, str(e))
            return EXIT_INFRA_FAILURE
