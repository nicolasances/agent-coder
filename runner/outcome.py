"""The one place that turns an exception into an exit code (docs/concept.md §4.5)."""

from runner.api.storage.agent_data import TaskSpecParsingError
from runner.git.gitops import BaseBranchNotFoundError
from runner.model.exit_codes import EXIT_OK, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE, EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_SIGTERM
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.util.skills import SkillsInstallError


def exit_code_from_exception(exception: Exception | SystemExit) -> int:

    if isinstance(exception, SystemExit):
        return EXIT_SIGTERM
    if isinstance(exception, NothingToPullError):
        return EXIT_OK
    if isinstance(exception, MalformedMessageError):
        return EXIT_MALFORMED_MESSAGE
    if isinstance(exception, TaskSpecParsingError):
        return EXIT_MALFORMED_TASK
    if isinstance(exception, BaseBranchNotFoundError):
        return EXIT_BASE_BRANCH_NOT_FOUND
    if isinstance(exception, SkillsInstallError):
        return EXIT_SKILLS_INSTALL_FAILED

    return EXIT_INFRA_FAILURE


def exception_message(exception: Exception | SystemExit) -> str | None:
    """What to tell about a failure: the exception's text, or None to use the exit code's fixed sentence.
    The argument of a SystemExit is an exit status, not a message."""

    if isinstance(exception, SystemExit):
        return None

    return str(exception) or None
