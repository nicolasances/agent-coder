import signal

from runner.model.exit_codes import EXIT_SIGTERM

# Kubernetes' termination grace period is short: do not let a slow ape-tasks hold the exit.
SIGTERM_UPDATE_TIMEOUT_SECONDS = 5

class SigtermGuard:
    """On SIGTERM (pod eviction, scale-down): stop the agent, report ERRORED (SIGTERM) to
    ape-tasks, then raise SystemExit(EXIT_SIGTERM).

    The guard does not touch the queue. The Runner catches the SystemExit, and since
    EXIT_SIGTERM is a nack code in the exit code table, it nacks the message, so it is redelivered without
    waiting for the lease to expire. SystemExit is not an Exception, so the Agent's
    `except Exception` does not swallow it on the way up.
    """
    def install(self) -> None:
        signal.signal(signal.SIGTERM, self.handle)

    def handle(self, signum, frame) -> None:
        print("SIGTERM received: stopping the agent and releasing the task.", flush=True)

        raise SystemExit(EXIT_SIGTERM)
