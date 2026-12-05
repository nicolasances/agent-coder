import signal

from runner.harness.harness import Harness
from runner.model import error_codes
from runner.api.ape_tasks import STATUS_ERRORED, utc_timestamp, ApeTasksClient
from runner.model.exit_codes import EXIT_SIGTERM

# Kubernetes' termination grace period is short: do not let a slow ape-tasks hold the exit.
SIGTERM_UPDATE_TIMEOUT_SECONDS = 5


class SigtermGuard:
    """On SIGTERM (pod eviction, scale-down): stop the agent, nack at once so the message
    is redelivered without waiting for the lease to expire, then exit.

    SystemExit is not an Exception, so it is not swallowed by the run's `except Exception`
    and the run cannot go on to ack the message it just nacked.
    """
    harness: Harness | None
    task_id: str | None

    def __init__(self, queue):
        self.queue = queue  # None in local mode: nothing to nack.
        self.harness = None  # Set once the agent exists.
        self.ape_tasks = ApeTasksClient()  # Set once the ape-tasks client exists.
        self.task_id = None  # Set together with the client. Without it nothing is reported.

    def install(self) -> None:
        signal.signal(signal.SIGTERM, self.handle)

    def handle(self, signum, frame) -> None:
        print("SIGTERM received: stopping the agent and releasing the task.", flush=True)

        if self.harness is not None:
            self.harness.stop()

        if self.queue is not None:
            self.queue.nack()

        if self.ape_tasks is not None and self.task_id is not None:
            self.ape_tasks.post_update(self.task_id, STATUS_ERRORED, {"timestamp": utc_timestamp(), "errorCode": error_codes.SIGTERM, "errorMessage": error_codes.ERROR_MESSAGES[error_codes.SIGTERM]}, timeout_seconds=SIGTERM_UPDATE_TIMEOUT_SECONDS)

        raise SystemExit(EXIT_SIGTERM)
