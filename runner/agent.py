
import os

from runner.harness.harness import Harness
from runner.model.task import TaskSpec
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.api.ape_tasks import STATUS_COMPLETED, STATUS_ERRORED, STATUS_STARTED, ApeTasksClient, utc_timestamp
from runner.util.skills import SkillsInstallError, install_skills
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.model import error_codes
from runner.git.gitops import BaseBranchNotFoundError, GitOps

SECRET_NAME_APE_API_KEY = "agent-coder-ape-api-key"
AGENT_NAME = "coder"
EXIT_CODE_TO_ERROR_CODE = {
    EXIT_NO_CHANGE: error_codes.NO_CHANGE,
    EXIT_TASK_FAILED: error_codes.TASK_FAILED,
    EXIT_VALIDATION_FAILED: error_codes.VALIDATION_FAILED,
    EXIT_INFRA_FAILURE: error_codes.INFRA_FAILURE,
    EXIT_TIMEOUT: error_codes.TIMEOUT,
}

class Agent: 

    def __init__(self, harness: Harness, timeout_seconds: int): 

        self.agent_bucket = f"{os.environ.get('GCP_PID')}-agents-data"
        self.ape_tasks_client = ApeTasksClient()
        self.harness = harness
        self.timeout_seconds = timeout_seconds

    def run(self, task: TaskSpec) -> int: 

        try: 
            # 2. Tell ape-tasks that the run started
            self.ape_tasks_client.post_update(task.task_id, STATUS_STARTED, {"timestamp": utc_timestamp()})

            # 3. Install the latest skills. 
            install_skills()

            git_ops = GitOps(repoURL=task.repo_url, branch=task.base_branch)

            # 4. Idempotency: a redelivered message must not start a second 3 hour run for the same issue
            existing_pr_url = git_ops.find_open_pr_url_for_issue(task.issue_url)

            if existing_pr_url:
                print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
                self.ape_tasks_client.report_completed(task.task_id, task, existing_pr_url)
                return EXIT_OK

            # 5. Initialize the harness and set the git identity for commits
            self.harness.git_identity = git_ops.lookup_git_identity()

            # 6. Clone the repo
            git_ops.clone_repo()

            # 7. Build and run the command in the cloned repo, tracing every stdout line to GCS
            harness_exist_code = self.harness.run_task(task, workdir=git_ops.local_path, timeout_seconds=self.timeout_seconds)

            exit_code = map_harness_exit(harness_exist_code)

            # 8. Report the outcome
            if exit_code == EXIT_OK:
                pr_url = git_ops.find_open_pr_url_for_issue(task.issue_url)

                if pr_url:
                    self.ape_tasks_client.report_completed(task.task_id, task, pr_url)
                else:
                    self.ape_tasks_client.report_errored(task.task_id, error_codes.PR_NOT_FOUND)

            elif exit_code == EXIT_TASK_FAILED:
                self.ape_tasks_client.report_errored(task.task_id, error_codes.TASK_FAILED, f"The agent exited with code {exit_code}.")

            else:
                self.ape_tasks_client.report_errored(task.task_id, EXIT_CODE_TO_ERROR_CODE[exit_code])

            return exit_code
            
        except SkillsInstallError as e:
            print(e)
            self.ape_tasks_client.report_errored(task.task_id, error_codes.SKILLS_INSTALL_FAILED, str(e) or error_codes.ERROR_MESSAGES[error_codes.SKILLS_INSTALL_FAILED])
            return EXIT_INFRA_FAILURE
        
        except BaseBranchNotFoundError as e:
            # A missing base branch cannot fix itself: fail the task (ack) instead of retrying for a day
            print(e, flush=True)
            self.ape_tasks_client.report_errored(task.task_id, error_codes.BASE_BRANCH_NOT_FOUND, str(e))
            return EXIT_TASK_FAILED

        except MalformedMessageError as e:
            return EXIT_TASK_FAILED
        
        except NothingToPullError as e:
            return EXIT_OK

        except Exception as e:
            print(f"Infra failure while running task '{task.task_id}': {e}", flush=True)
            self.ape_tasks_client.report_errored(task.task_id, error_codes.INFRA_FAILURE, str(e))
            return EXIT_INFRA_FAILURE
