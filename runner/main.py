import os
from typing import Callable

from runner.agent import Agent, AGENT_NAME
from runner.model.exit_codes import EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.harness.harness import HarnessInit
from runner.task.task import TaskManager
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.shutdown import SigtermGuard

from .harness.claude import Claude

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800

def task_timeout_seconds() -> int:
    return int(os.environ.get("TASK_TIMEOUT_SECONDS", DEFAULT_TASK_TIMEOUT_SECONDS))

def run_queued(heartbeat_interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS) -> int:
    """Pull one task, run it, and ack or nack the message by outcome."""
    
    agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"
    task_manager = TaskManager(task_bucket_name=agent_bucket_name)

    try: 

        task = task_manager.pull_task()
        
        harness = Claude().initialize(HarnessInit(agent_bucket_name, f"{AGENT_NAME}/{task.task_id}/trace.json"))

        guard = SigtermGuard(task_manager.queue)
        guard.harness = harness
        guard.task_id = task.task_id
        guard.install()

        # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
        heartbeat = LeaseHeartbeat(task_manager.queue.extend, heartbeat_interval_seconds)
        heartbeat.start()

        try:
            exit_code = Agent(harness, task_timeout_seconds()).run(task)
            
        except Exception as e:
            print(f"Infra failure while running task '{task.task_id}': {e}", flush=True)
            exit_code = EXIT_INFRA_FAILURE

        finally:
            heartbeat.stop()

        if should_nack(exit_code):
            task_manager.queue.nack()
        else:
            task_manager.queue.ack()

        return exit_code
    
    except MalformedMessageError as e:
        exit_code = EXIT_TASK_FAILED
    except NothingToPullError as e:
        exit_code = EXIT_OK
    except Exception as e:
        print(f"Failure while running task: {e}", flush=True)
        exit_code = EXIT_INFRA_FAILURE

    if should_nack(exit_code):
        task_manager.queue.nack()
    else:
        task_manager.queue.ack()

    return exit_code

def main() -> int:
    return run_queued()


if __name__ == "__main__":
    exit_code = main()
    exit(exit_code)
