import os
from typing import Callable

from runner.agent import Agent
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.harness.harness import HarnessInit
from runner.task.task import TaskManager
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.shutdown import SigtermGuard

from .harness.claude import Claude

# This container's identity within the shared agent-tasks bucket. Fixed, not
# configurable — it names *this* repo, not a per-deployment choice.
# Layout: gs://{GCP_PID}-agents-data/coder/{taskId}/task.json (docs/concept.md §4.1, §4.4).
AGENT_NAME = "coder"

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800

def task_timeout_seconds() -> int:
    return int(os.environ.get("TASK_TIMEOUT_SECONDS", DEFAULT_TASK_TIMEOUT_SECONDS))

def run_queued(queue: TaskQueue, heartbeat_interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS) -> int:
    """Pull one task, run it, and ack or nack the message by outcome."""
    
    agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"

    try: 

        task = TaskManager(task_bucket_name=agent_bucket_name).pull_task()
        
        harness = Claude().initialize(HarnessInit(agent_bucket_name, f"{AGENT_NAME}/{task.task_id}/trace.json"))

        guard = SigtermGuard(queue)
        guard.harness = harness
        guard.task_id = task.task_id
        guard.install()

        # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
        heartbeat = LeaseHeartbeat(queue.extend, heartbeat_interval_seconds)
        heartbeat.start()

        try:
            exit_code = Agent(harness, task_timeout_seconds()).run(task)
            
        except Exception as e:
            print(f"Infra failure while running task '{task.task_id}': {e}", flush=True)
            exit_code = EXIT_INFRA_FAILURE

        finally:
            heartbeat.stop()

        if should_nack(exit_code):
            queue.nack()
        else:
            queue.ack()

        return exit_code
    
    except MalformedMessageError as e:
        return EXIT_TASK_FAILED
    except NothingToPullError as e:
        return EXIT_OK

def main() -> int:

    queue = TaskQueue.from_env()

    return run_queued(queue)


if __name__ == "__main__":
    exit_code = main()
    exit(exit_code)
