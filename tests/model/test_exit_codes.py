from runner.model.exit_codes import EXIT_CODES, EXIT_OK, EXIT_NO_CHANGE, EXIT_PR_NOT_FOUND, EXIT_TASK_FAILED, EXIT_VALIDATION_FAILED, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE, EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_TIMEOUT, EXIT_SIGTERM, exit_code_info, map_harness_exit


def test_every_exit_code_has_a_name_and_a_fixed_message():
    for code, info in EXIT_CODES.items():
        assert info.name, code
        assert info.message, code


def test_names_are_the_error_codes_ape_tasks_already_knows():
    expected = {
        EXIT_NO_CHANGE: "NO_CHANGE",
        EXIT_PR_NOT_FOUND: "PR_NOT_FOUND",
        EXIT_TASK_FAILED: "TASK_FAILED",
        EXIT_VALIDATION_FAILED: "VALIDATION_FAILED",
        EXIT_MALFORMED_TASK: "MALFORMED_TASK",
        EXIT_BASE_BRANCH_NOT_FOUND: "BASE_BRANCH_NOT_FOUND",
        EXIT_MALFORMED_MESSAGE: "MALFORMED_MESSAGE",
        EXIT_INFRA_FAILURE: "INFRA_FAILURE",
        EXIT_SKILLS_INSTALL_FAILED: "SKILLS_INSTALL_FAILED",
        EXIT_TIMEOUT: "TIMEOUT",
        EXIT_SIGTERM: "SIGTERM",
    }

    for code, name in expected.items():
        assert exit_code_info(code).name == name


def test_values_follow_the_documented_ranges():
    assert (EXIT_OK, EXIT_NO_CHANGE, EXIT_PR_NOT_FOUND) == (0, 10, 11)
    assert (EXIT_TASK_FAILED, EXIT_VALIDATION_FAILED, EXIT_MALFORMED_TASK, EXIT_BASE_BRANCH_NOT_FOUND, EXIT_MALFORMED_MESSAGE) == (20, 21, 22, 23, 24)
    assert (EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED) == (30, 31)
    assert (EXIT_TIMEOUT, EXIT_SIGTERM) == (40, 143)


def test_only_infra_failures_and_sigterm_are_nacked():
    nacked = {code for code, info in EXIT_CODES.items() if info.nack}

    assert nacked == {EXIT_INFRA_FAILURE, EXIT_SKILLS_INSTALL_FAILED, EXIT_SIGTERM}


def test_fixed_messages_do_not_quote_exit_code_numbers():
    for code, info in EXIT_CODES.items():
        assert "exit code" not in info.message.lower(), code


def test_harness_success_maps_to_ok():
    assert map_harness_exit(0) == EXIT_OK


def test_harness_timeout_passes_through():
    assert map_harness_exit(40) == EXIT_TIMEOUT


def test_any_other_harness_exit_maps_to_task_failed():
    for code in [1, 2, 10, 21, 30, 31, 143]:
        assert map_harness_exit(code) == EXIT_TASK_FAILED, code
