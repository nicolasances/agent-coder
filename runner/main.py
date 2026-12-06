import os
from typing import Callable

from runner.agent import Agent, AgentRunException
from runner.api.ape_tasks import ApeTasksClient
from runner.model.exit_codes import EXIT_SIGTERM, EXIT_INFRA_FAILURE, EXIT_NO_CHANGE, EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_VALIDATION_FAILED, map_harness_exit, should_nack
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError, TaskQueue
from runner.util.results import ApeReporter
from runner.util.shutdown import SigtermGuard
from runner.model import error_codes

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800
AGENT_NAME = "coder"

class Runner: 

    def __init__(self): 
        self.task_timeout = int(os.environ.get("TASK_TIMEOUT_SECONDS", DEFAULT_TASK_TIMEOUT_SECONDS))
        self.agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"

        self.queue = TaskQueue.from_env()
        self.ape = ApeTasksClient()
        self.ape_reporter = ApeReporter(self.ape)
        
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
        task_id = ""
        agent = None

        try: 

            task_id = self.queue.pull_task_from_queue()

            self.ape.report_started(task_id)

            # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
            heartbeat = LeaseHeartbeat(self.queue.extend, HEARTBEAT_INTERVAL_SECONDS)
            heartbeat.start()

            agent = Agent(agent_name=AGENT_NAME, task_id=task_id, timeout_seconds=self.task_timeout)

            result = agent.run()

            self.ape_reporter.report(result)

            return result.exit_code

        except MalformedMessageError as e:
            exit_code = EXIT_TASK_FAILED
            self.ape_reporter.report_exception(task_id, e)
        
        except NothingToPullError as e:
            exit_code = EXIT_OK
            self.ape_reporter.report_exception(task_id, e)

        except SystemExit as e:
            exit_code = EXIT_SIGTERM
            self.ape_reporter.report_exception(task_id, e)
            if agent: 
                agent.stop()
        
        except Exception as e:
            print(f"Failure while running task: {e}", flush=True)
            exit_code = EXIT_INFRA_FAILURE
            self.ape_reporter.report_exception(task_id, e)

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
