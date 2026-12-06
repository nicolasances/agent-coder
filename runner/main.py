import os
from typing import Callable

from runner.agent import Agent, OpenPRAlreadyExistError
from runner.api.ape_tasks import ApeTasksClient
from runner.api.storage.agent_data import TaskDataStorage, TaskSpecParsingError
from runner.git.gitops import GitOps
from runner.model.exit_codes import EXIT_SIGTERM, EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.harness.harness import HarnessInit
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.shutdown import SigtermGuard
from .harness.claude import Claude
from runner.model import error_codes

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800
AGENT_NAME = "coder"

EXIT_CODE_TO_ERROR_CODE = {
    EXIT_NO_CHANGE: error_codes.NO_CHANGE,
    EXIT_TASK_FAILED: error_codes.TASK_FAILED,
    EXIT_VALIDATION_FAILED: error_codes.VALIDATION_FAILED,
    EXIT_INFRA_FAILURE: error_codes.INFRA_FAILURE,
    EXIT_TIMEOUT: error_codes.TIMEOUT,
}


class Runner: 

    def __init__(self): 
        self.task_timeout = int(os.environ.get("TASK_TIMEOUT_SECONDS", DEFAULT_TASK_TIMEOUT_SECONDS))
        self.agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"

        self.queue = TaskQueue.from_env()
        self.ape = ApeTasksClient()
        
        self.sigterm_guard = SigtermGuard()
        self.sigterm_guard.install()


    def run(self): 
        """Pull one task, run it, and ack or nack the message by outcome.
        Role of this class is:
        - Managing the queue
        - Initializations
        - Pulling the task 
        - Triggering the task run
        """
        exit_code = EXIT_INFRA_FAILURE
        heartbeat = None
        task_id = None
        harness = None

        try: 

            task_id = self.queue.pull_task_from_queue()

            self.ape.report_started(task_id)

            # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
            heartbeat = LeaseHeartbeat(self.queue.extend, HEARTBEAT_INTERVAL_SECONDS)
            heartbeat.start()
            
            task_data_storage = TaskDataStorage(agent_name=AGENT_NAME, task_id=task_id)

            task = task_data_storage.get_task()

            git = GitOps(repoURL=task.repo_url, branch=task.base_branch)
            
            harness = Claude().initialize(HarnessInit(task_data_storage, git))

            result = Agent(harness, task, git, self.task_timeout).run(task)

            exit_code = result.exit_code

            if exit_code == EXIT_OK: 
                if result.pr: 
                    self.ape.report_completed(task.task_id, task, result.pr)
                else: 
                    self.ape.report_errored(task.task_id, error_codes.PR_NOT_FOUND)
            elif exit_code == EXIT_TASK_FAILED:
                self.ape.report_errored(task.task_id, result.error_code if result.error_code else error_codes.TASK_FAILED, f"The agent exited with code {exit_code}.")
            else:
                self.ape.report_errored(task.task_id, EXIT_CODE_TO_ERROR_CODE[exit_code])

        except MalformedMessageError as e:
            exit_code = EXIT_TASK_FAILED
        
        except NothingToPullError as e:
            exit_code = EXIT_OK

        except TaskSpecParsingError as e: 
            exit_code = EXIT_OK
            if task_id: 
                self.ape.report_errored(task_id, error_codes.MALFORMED_TASK)

        except OpenPRAlreadyExistError as e: 
            exit_code = EXIT_OK
            print(f"An open PR already exists for {task.issue_url}: skipping the run.", flush=True)
            self.ape.report_completed(task.task_id, task, e.existing_pr)
            return EXIT_OK
        
        except SystemExit as e:
            exit_code = EXIT_SIGTERM
            if harness: 
                harness.stop()
            if task_id: 
                self.ape.report_errored(task_id, error_codes.SIGTERM)
        
        except Exception as e:
            exit_code = EXIT_INFRA_FAILURE
            print(f"Failure while running task: {e}", flush=True)
            if task_id:
                self.ape.report_errored(task_id, error_codes.INFRA_FAILURE, str(e))

        finally: 
            if heartbeat is not None:
                heartbeat.stop()

            if should_nack(exit_code):
                self.queue.nack()
            else:
                self.queue.ack()

        return exit_code



if __name__ == "__main__":

    exit_code = Runner().run()

    exit(exit_code)
