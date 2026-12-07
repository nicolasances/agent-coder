
from runner.agent import AgentRunException
from runner.model.exit_codes import exit_code_from_exception, map_harness_exit
from runner.pubsub.task_queue import MalformedMessageError, NothingToPullError
from runner.model.exit_codes import EXIT_OK, EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT, EXIT_SIGTERM, EXIT_VALIDATION_FAILED

def test_malformed_message_is_task_failed(): 
    code = exit_code_from_exception(MalformedMessageError())
    
    assert(code == EXIT_TASK_FAILED)

def test_nothing_to_pull_is_ok(): 
    code = exit_code_from_exception(NothingToPullError())
    
    assert(code == EXIT_OK)

def test_system_exit_is_sigterm(): 
    code = exit_code_from_exception(SystemExit(""))
    
    assert(code == EXIT_SIGTERM)

def test_agent_run_exception_is_task_failed(): 
    code = exit_code_from_exception(AgentRunException(""))
    
    assert(code == EXIT_TASK_FAILED)

def test_generic_exception_is_infra_failure(): 
    code = exit_code_from_exception(Exception(""))
    
    assert(code == EXIT_INFRA_FAILURE)

def test_harness_success_maps_to_ok():
    assert map_harness_exit(0) == EXIT_OK


def test_harness_taxonomy_codes_pass_through_unchanged():
    for code in [EXIT_NO_CHANGE, EXIT_TASK_FAILED, EXIT_VALIDATION_FAILED, EXIT_INFRA_FAILURE, EXIT_TIMEOUT]:
        assert map_harness_exit(code) == code


def test_unknown_nonzero_harness_exit_maps_to_task_failed():
    assert map_harness_exit(1) == EXIT_TASK_FAILED


def test_agent_run_exception_with_infra_failure_is_infra_failure():
    """A clone error is wrapped as AgentRunException(INFRA_FAILURE): it must stay retryable (exit 30)"""
    from runner.model import error_codes

    code = exit_code_from_exception(AgentRunException(error_codes.INFRA_FAILURE))

    assert(code == EXIT_INFRA_FAILURE)

def test_agent_run_exception_with_permanent_error_is_task_failed():
    from runner.model import error_codes

    for error_code in [error_codes.BASE_BRANCH_NOT_FOUND, error_codes.MALFORMED_TASK]:
        assert exit_code_from_exception(AgentRunException(error_code)) == EXIT_TASK_FAILED
