import json

from runner.harness.claude import Claude


def line(obj: dict) -> str:
    return json.dumps(obj) + "\n"


def test_each_assistant_content_block_becomes_one_event_in_order():
    stdout_line = line({"type": "assistant", "message": {"content": [
        {"type": "thinking", "thinking": "Let me look at the issue."},
        {"type": "text", "text": "I'll read the file."},
        {"type": "tool_use", "id": "toolu_01", "name": "Read", "input": {"file_path": "src/index.ts"}},
    ]}})

    events = Claude().to_events(stdout_line)

    assert events == [
        {"kind": "thinking", "text": "Let me look at the issue."},
        {"kind": "text", "text": "I'll read the file."},
        {"kind": "tool_call", "toolCallId": "toolu_01", "name": "Read", "input": {"file_path": "src/index.ts"}},
    ]


def test_a_tool_result_with_text_content():
    stdout_line = line({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "file contents", "is_error": False}]}})

    assert Claude().to_events(stdout_line) == [{"kind": "tool_result", "toolCallId": "toolu_01", "isError": False, "content": "file contents"}]


def test_structured_tool_result_content_is_flattened_to_text():
    stdout_line = line({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_02", "is_error": True, "content": [
        {"type": "text", "text": "line one"},
        {"type": "image", "source": {}},
        {"type": "text", "text": "line two"},
    ]}]}})

    assert Claude().to_events(stdout_line) == [{"kind": "tool_result", "toolCallId": "toolu_02", "isError": True, "content": "line one\nline two"}]


def test_a_tool_result_without_is_error_is_not_an_error():
    stdout_line = line({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_03", "content": "ok"}]}})

    assert Claude().to_events(stdout_line)[0]["isError"] is False


def test_empty_blocks_give_no_event():
    stdout_line = line({"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": ""}]}})

    assert Claude().to_events(stdout_line) == []


def test_system_and_result_lines_give_no_event():
    assert Claude().to_events(line({"type": "system", "subtype": "init"})) == []
    assert Claude().to_events(line({"type": "result", "usage": {"input_tokens": 1}})) == []


def test_a_line_that_is_not_json_gives_no_event():
    assert Claude().to_events("warning: something\n") == []


def test_a_line_with_an_unexpected_shape_gives_no_event():
    assert Claude().to_events(line({"type": "assistant", "message": "not an object"})) == []
    assert Claude().to_events(line(["a", "list"])) == []


def test_usage_comes_from_the_result_line_with_its_cost():
    stdout_line = line({"type": "result", "usage": {"input_tokens": 10, "output_tokens": 5}, "total_cost_usd": 0.42})

    assert Claude().usage(stdout_line) == {"input_tokens": 10, "output_tokens": 5, "total_cost_usd": 0.42}


def test_no_usage_on_other_lines():
    assert Claude().usage(line({"type": "assistant", "message": {"content": []}})) is None
    assert Claude().usage("not json\n") is None
