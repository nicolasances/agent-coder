import os
from typing import Callable

from runner.agent import Agent
from runner.api.ape_tasks import ApeTasksClient
from runner.api.storage.agent_data import TaskDataStorage
from runner.git.gitops import GitOps
from runner.model.exit_codes import EXIT_SIGTERM, EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.harness.harness import HarnessInit
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.shutdown import SigtermGuard
from .harness.claude import Claude

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800
AGENT_NAME = "coder"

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

        try: 

            task_id = self.queue.pull_task_from_queue()

            # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
            heartbeat = LeaseHeartbeat(self.queue.extend, HEARTBEAT_INTERVAL_SECONDS)
            heartbeat.start()
            
            task_data_storage = TaskDataStorage(agent_name=AGENT_NAME, task_id=task_id)

            task = task_data_storage.get_task()

            git = GitOps(repoURL=task.repo_url, branch=task.base_branch)
            
            harness = Claude().initialize(HarnessInit(task_data_storage, git))

            self.sigterm_guard.harness = harness
            self.sigterm_guard.task_id = task.task_id

            exit_code = Agent(harness, task, git, self.task_timeout).run(task)
                
        except MalformedMessageError as e:
            exit_code = EXIT_TASK_FAILED
        
        except NothingToPullError as e:
            exit_code = EXIT_OK
        
        except SystemExit as e:
            exit_code = EXIT_SIGTERM
        
        except Exception as e:
            print(f"Failure while running task: {e}", flush=True)
            exit_code = EXIT_INFRA_FAILURE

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
