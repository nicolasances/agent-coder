from runner.events.redaction import REDACTED, Redactor


def test_masks_the_exact_value_of_a_loaded_secret():
    redactor = Redactor(lambda: ["s3cr3t-value-123"])

    event = redactor.redact({"kind": "text", "text": "the token is s3cr3t-value-123, use it"})

    assert event["text"] == f"the token is {REDACTED}, use it"


def test_masks_secrets_nested_in_tool_inputs():
    redactor = Redactor(lambda: ["s3cr3t-value-123"])

    event = redactor.redact({"kind": "tool_call", "input": {"command": "curl -H s3cr3t-value-123", "args": ["x", "s3cr3t-value-123"]}})

    assert event["input"] == {"command": f"curl -H {REDACTED}", "args": ["x", REDACTED]}


def test_reads_the_loaded_secrets_at_each_call():
    secrets = []
    redactor = Redactor(lambda: secrets)

    secrets.append("loaded-later-secret")

    assert redactor.redact({"text": "loaded-later-secret"})["text"] == REDACTED


def test_ignores_secret_values_too_short_to_be_meaningful():
    redactor = Redactor(lambda: ["", "abc"])

    assert redactor.redact({"text": "abc def"})["text"] == "abc def"


def test_masks_github_tokens():
    redactor = Redactor(lambda: [])

    event = redactor.redact({"text": "ghp_abcdefghijklmnopqrstuvwxyz0123456789 and github_pat_11ABCDEFG0123456789_abcdefghijklmnop"})

    assert event["text"] == f"{REDACTED} and {REDACTED}"


def test_masks_anthropic_keys():
    redactor = Redactor(lambda: [])

    assert redactor.redact({"text": "key=sk-ant-oat01-abcdefghijklmnop"})["text"] == f"key={REDACTED}"


def test_masks_bearer_tokens_but_keeps_the_scheme():
    redactor = Redactor(lambda: [])

    assert redactor.redact({"text": "Authorization: Bearer abc.def-ghi_jkl"})["text"] == f"Authorization: Bearer {REDACTED}"


def test_masks_private_key_blocks():
    redactor = Redactor(lambda: [])
    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nIBAAK\n-----END RSA PRIVATE KEY-----"

    assert redactor.redact({"text": f"before {key} after"})["text"] == f"before {REDACTED} after"


def test_leaves_non_string_values_and_keys_alone():
    redactor = Redactor(lambda: ["s3cr3t-value-123"])

    event = redactor.redact({"seq": 3, "isError": False, "input": {"s3cr3t-value-123": None}})

    assert event == {"seq": 3, "isError": False, "input": {"s3cr3t-value-123": None}}


def test_does_not_modify_the_event_it_was_given():
    redactor = Redactor(lambda: ["s3cr3t-value-123"])
    event = {"text": "s3cr3t-value-123"}

    redactor.redact(event)

    assert event == {"text": "s3cr3t-value-123"}


# ------------------------------------------------------------------------------------------------------
# .env files
# ------------------------------------------------------------------------------------------------------

def test_the_result_of_reading_a_dotenv_file_is_masked():
    redactor = Redactor(lambda: [])

    redactor.redact({"kind": "tool_call", "toolCallId": "t1", "name": "Read", "input": {"file_path": "/workspace/repo/.env"}})
    result = redactor.redact({"kind": "tool_result", "toolCallId": "t1", "isError": False, "content": "DB_PASSWORD=hunter2"})

    assert result["content"] == REDACTED


def test_the_result_of_a_shell_command_on_a_dotenv_file_is_masked():
    redactor = Redactor(lambda: [])

    redactor.redact({"kind": "tool_call", "toolCallId": "t1", "name": "Bash", "input": {"command": "cat .env.local"}})

    assert redactor.redact({"kind": "tool_result", "toolCallId": "t1", "isError": False, "content": "KEY=v"})["content"] == REDACTED


def test_what_is_written_to_a_dotenv_file_is_masked_but_the_path_is_kept():
    redactor = Redactor(lambda: [])

    event = redactor.redact({"kind": "tool_call", "toolCallId": "t1", "name": "Write", "input": {"file_path": ".env", "content": "KEY=v"}})

    assert event["input"] == {"file_path": ".env", "content": REDACTED}


def test_results_of_other_tool_calls_are_not_masked():
    redactor = Redactor(lambda: [])

    redactor.redact({"kind": "tool_call", "toolCallId": "t1", "name": "Read", "input": {"file_path": "src/environment.ts"}})

    assert redactor.redact({"kind": "tool_result", "toolCallId": "t1", "isError": False, "content": "export const x = 1"})["content"] == "export const x = 1"
