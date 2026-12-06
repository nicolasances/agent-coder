from runner.model.error_codes import ERROR_MESSAGES, ERROR_CODES


def test_every_error_code_has_a_fixed_message():
    for code in ERROR_CODES:
        assert ERROR_MESSAGES[code]
