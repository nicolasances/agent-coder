"""Exit code taxonomy (docs/concept.md §4.5): the single vocabulary for the outcome of a run.

Each exit code carries the name sent to ape-tasks as `errorCode`, a fixed message and the Pub/Sub decision.
The ranges are a convention for readers, the table below is what the code reads:

    0     success                              ack
    1x    finished, no PR to show              ack
    2x    permanent failure, a retry can't fix it   ack
    3x    infra failure, a retry may fix it    nack
    4x    timeout                              ack
    143   SIGTERM                              nack
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ExitCodeInfo:
    name: str
    message: str
    nack: bool


EXIT_OK = 0
EXIT_NO_CHANGE = 10
EXIT_PR_NOT_FOUND = 11
EXIT_TASK_FAILED = 20
EXIT_VALIDATION_FAILED = 21
EXIT_MALFORMED_TASK = 22
EXIT_BASE_BRANCH_NOT_FOUND = 23
EXIT_MALFORMED_MESSAGE = 24
EXIT_INFRA_FAILURE = 30
EXIT_SKILLS_INSTALL_FAILED = 31
EXIT_TIMEOUT = 40
EXIT_SIGTERM = 143

EXIT_CODES = {
    EXIT_OK: ExitCodeInfo("COMPLETED", "The task completed and a pull request was found.", nack=False),
    EXIT_NO_CHANGE: ExitCodeInfo("NO_CHANGE", "The agent concluded that no change was required.", nack=False),
    EXIT_PR_NOT_FOUND: ExitCodeInfo("PR_NOT_FOUND", "The agent exited successfully but no open pull request was found for the issue.", nack=False),
    EXIT_TASK_FAILED: ExitCodeInfo("TASK_FAILED", "The agent could not complete the task.", nack=False),
    EXIT_VALIDATION_FAILED: ExitCodeInfo("VALIDATION_FAILED", "The agent produced changes that did not pass validation.", nack=False),
    EXIT_MALFORMED_TASK: ExitCodeInfo("MALFORMED_TASK", "The task spec stored in the bucket is malformed.", nack=False),
    EXIT_BASE_BRANCH_NOT_FOUND: ExitCodeInfo("BASE_BRANCH_NOT_FOUND", "The base branch does not exist in the repository.", nack=False),
    EXIT_MALFORMED_MESSAGE: ExitCodeInfo("MALFORMED_MESSAGE", "The Pub/Sub message is malformed.", nack=False),
    EXIT_INFRA_FAILURE: ExitCodeInfo("INFRA_FAILURE", "The run failed because of an infrastructure error.", nack=True),
    EXIT_SKILLS_INSTALL_FAILED: ExitCodeInfo("SKILLS_INSTALL_FAILED", "The skills could not be installed.", nack=True),
    EXIT_TIMEOUT: ExitCodeInfo("TIMEOUT", "The run timed out and the agent was stopped.", nack=False),
    EXIT_SIGTERM: ExitCodeInfo("SIGTERM", "Run interrupted by SIGTERM; the task will be redelivered.", nack=True),
}


def exit_code_info(exit_code: int) -> ExitCodeInfo:

    return EXIT_CODES[exit_code]


def map_harness_exit(harness_exit_code: int) -> int:
    """Map whatever the agent CLI returned onto the taxonomy.

    The CLI cannot choose a meaningful exit code, so only 0 (success) and 40 (timeout, set by the runner)
    are kept. Any other code is a failed task: the CLI gives us no way to tell "could not solve it"
    from "model unreachable", so the cautious reading is "do not retry" (retrying a 3 hour run is the expensive mistake).
    """

    if harness_exit_code in (EXIT_OK, EXIT_TIMEOUT):
        return harness_exit_code

    return EXIT_TASK_FAILED
