import os
from typing import Callable

from runner.agent import Agent
from runner.api.ape_tasks import ApeTasksClient
from runner.events.stream import EventStream
from runner.model.exit_codes import EXIT_INFRA_FAILURE
from runner.outcome import exception_message, exit_code_from_exception
from runner.util.ack import QueueAcker
from runner.util.lease import HEARTBEAT_INTERVAL_SECONDS, LeaseHeartbeat
from runner.pubsub.task_queue import TaskQueue
from runner.util.results import ApeReporter
from runner.util.shutdown import SigtermGuard

# Internal bound on one run (US-05). Kubernetes' activeDeadlineSeconds (3h15m) is only the backstop.
DEFAULT_TASK_TIMEOUT_SECONDS = 10800
AGENT_NAME = "coder"

# How long the end of a run waits for the event stream to be sent, before the final status update.
# Shorter on SIGTERM, so that the flush and the ERRORED update fit in Kubernetes' termination grace period.
STREAM_FLUSH_SECONDS = 10
SIGTERM_STREAM_FLUSH_SECONDS = 3

class Runner: 

    def __init__(self): 
        self.task_timeout = int(os.environ.get("TASK_TIMEOUT_SECONDS", DEFAULT_TASK_TIMEOUT_SECONDS))
        self.agent_bucket_name = f"{os.environ.get('GCP_PID')}-agents-data"

        self.queue = TaskQueue.from_env()
        self.ape = ApeTasksClient()
        self.ape_reporter = ApeReporter(self.ape)
        self.queue_acker = QueueAcker(self.queue)
        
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
        stream = None

        try: 

            task_id = self.queue.pull_task_from_queue()

            self.ape.report_started(task_id)

            # Lets the run be followed live in ape-tasks. Best effort: it never fails the run.
            stream = EventStream(self.ape, task_id)
            stream.start()

            # A run outlives Pub/Sub's 600s ack-deadline cap, so keep the lease alive until it ends.
            heartbeat = LeaseHeartbeat(self.queue.extend, HEARTBEAT_INTERVAL_SECONDS)
            heartbeat.start()

            agent = Agent(agent_name=AGENT_NAME, task_id=task_id, timeout_seconds=self.task_timeout, events=stream)

            result = agent.run()

            self._end_stream(stream, result.exit_code, None, STREAM_FLUSH_SECONDS)
            self.ape_reporter.report(result)
            self.queue_acker.ack_or_nack(result)

            exit_code = result.exit_code

        except Exception as e: 
            print(f"Failure while running task: {e}", flush=True)
            exit_code = exit_code_from_exception(e)
            self.queue_acker.ack_or_nack_exception(e)
            self._end_stream(stream, exit_code, exception_message(e), STREAM_FLUSH_SECONDS)
            self.ape_reporter.report_exception(task_id, e)

        except SystemExit as e: 
            print(f"Received SIGTERM: {e}", flush=True)
            exit_code = exit_code_from_exception(e)
            
            if agent: 
                agent.stop()

            self.queue_acker.ack_or_nack_exception(e)
            self._end_stream(stream, exit_code, None, SIGTERM_STREAM_FLUSH_SECONDS)
            self.ape_reporter.report_exception(task_id, e)

        finally: 
            if heartbeat is not None:
                heartbeat.stop()

        return exit_code

    @staticmethod
    def _end_stream(stream: EventStream | None, exit_code: int, message: str | None, flush_seconds: float) -> None:
        """End the run's event stream and send what is left of it. Nothing to end if the run never got a task."""

        if stream is None:
            return

        stream.run_ended(exit_code, message)
        stream.close(flush_seconds)



if __name__ == "__main__":

    exit_code = Runner().run()

    exit(exit_code)
