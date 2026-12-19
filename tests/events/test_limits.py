import json

from runner.events.limits import MAX_EVENT_BYTES, TRUNCATION_MARK, limit_size


def size(event: dict) -> int:
    return len(json.dumps(event))


def test_small_events_are_unchanged():
    event = {"kind": "tool_result", "toolCallId": "t", "isError": False, "content": "ok"}

    assert limit_size(event) == event


def test_tool_result_content_is_cut_to_8_kb_and_marked():
    event = limit_size({"kind": "tool_result", "toolCallId": "t", "isError": False, "content": "x" * 20_000})

    assert len(event["content"]) == 8 * 1024
    assert event["truncated"] is True


def test_text_kinds_are_cut_to_16_kb_and_end_with_the_mark():
    for kind in ("thinking", "text"):
        event = limit_size({"kind": kind, "text": "x" * 40_000})

        assert len(event["text"]) <= 16 * 1024
        assert event["text"].endswith(TRUNCATION_MARK)


def test_notice_text_is_cut_too():
    event = limit_size({"kind": "notice", "level": "error", "text": "x" * 40_000})

    assert event["text"].endswith(TRUNCATION_MARK)


def test_each_long_tool_input_string_is_cut_to_4_kb():
    event = limit_size({"kind": "tool_call", "toolCallId": "t", "name": "Write", "input": {"file_path": "a.py", "content": "x" * 10_000}})

    assert event["input"]["file_path"] == "a.py"
    assert len(event["input"]["content"]) <= 4 * 1024
    assert event["input"]["content"].endswith(TRUNCATION_MARK)


def test_tool_input_still_too_large_is_replaced_by_a_note():
    event = limit_size({"kind": "tool_call", "toolCallId": "t", "name": "MultiEdit", "input": {"edits": [{"old": "x" * 4000, "new": "y" * 4000} for _ in range(10)]}})

    assert list(event["input"]) == ["note"]
    assert size(event) <= MAX_EVENT_BYTES


def test_size_is_measured_as_sent_so_non_ascii_text_stays_under_the_limit():
    event = limit_size({"kind": "text", "text": "æøå" * 20_000})

    assert size(event) <= MAX_EVENT_BYTES
    assert event["text"].endswith(TRUNCATION_MARK)


def test_no_event_over_32_kb_is_ever_returned():
    event = limit_size({"kind": "run.ended", "exitCode": 0, "outcome": "COMPLETED", "usage": {"blob": "x" * 40_000}})

    assert event["kind"] == "notice"
    assert event["level"] == "warn"
    assert size(event) <= MAX_EVENT_BYTES
