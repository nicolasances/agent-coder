"""Error codes reported to ape-tasks in ERRORED updates (docs/features/task-status-updates.md).

Defined in one place, next to exit_codes.py. Free-form strings on the ape-tasks side: this file is the vocabulary.
"""

PR_NOT_FOUND = "PR_NOT_FOUND"
NO_CHANGE = "NO_CHANGE"
TASK_FAILED = "TASK_FAILED"
BASE_BRANCH_NOT_FOUND = "BASE_BRANCH_NOT_FOUND"
VALIDATION_FAILED = "VALIDATION_FAILED"
INFRA_FAILURE = "INFRA_FAILURE"
SKILLS_INSTALL_FAILED = "SKILLS_INSTALL_FAILED"
TIMEOUT = "TIMEOUT"
SIGTERM = "SIGTERM"
MALFORMED_TASK = "MALFORMED_TASK"

# The errorMessage used when there is no exception text to report.
ERROR_MESSAGES = {
    PR_NOT_FOUND: "The agent exited successfully but no open pull request was found for the issue.",
    NO_CHANGE: "The agent concluded that no change was required.",
    TASK_FAILED: "The agent exited with code 20.",
    BASE_BRANCH_NOT_FOUND: "The base branch does not exist in the repository.",
    VALIDATION_FAILED: "The agent produced changes that did not pass validation.",
    INFRA_FAILURE: "The run failed because of an infrastructure error.",
    SKILLS_INSTALL_FAILED: "The skills could not be installed.",
    TIMEOUT: "The run timed out and the agent was stopped.",
    SIGTERM: "Run interrupted by SIGTERM; the task will be redelivered.",
    MALFORMED_TASK: "The task spec stored in the bucket is malformed."
}

ERROR_CODES = list(ERROR_MESSAGES)
