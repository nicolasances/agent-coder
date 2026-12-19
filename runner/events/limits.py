"""Size limits on agent events (docs/features/F01-agent-reasoning-stream.md §4.6).

ape-tasks refuses events over 32 KB. Content is cut to what's enough to understand a run:
trace.json keeps the full content. Sizes are measured as sent (JSON), so that non-ASCII text
can't slip over the limit.
"""

import json

from runner.model.agent_event import KIND_NOTICE, KIND_TEXT, KIND_THINKING, KIND_TOOL_CALL, KIND_TOOL_RESULT, LEVEL_WARN

MAX_EVENT_BYTES = 32 * 1024
MAX_TOOL_RESULT_BYTES = 8 * 1024
MAX_TEXT_BYTES = 16 * 1024
MAX_TOOL_INPUT_STRING_BYTES = 4 * 1024

TRUNCATION_MARK = "… [truncated]"

TEXT_KINDS = (KIND_THINKING, KIND_TEXT, KIND_NOTICE)


def limit_size(event: dict) -> dict:
    """Return the event cut to the limits. An event that can't be cut enough is replaced by a warning notice."""

    kind = event.get("kind")
    limited = dict(event)

    if kind == KIND_TOOL_RESULT and _json_size(limited.get("content", "")) > MAX_TOOL_RESULT_BYTES:
        limited["content"] = _cut(limited["content"], MAX_TOOL_RESULT_BYTES)
        limited["truncated"] = True

    if kind in TEXT_KINDS and _json_size(limited.get("text", "")) > MAX_TEXT_BYTES:
        limited["text"] = _cut(limited["text"], MAX_TEXT_BYTES - _json_size(TRUNCATION_MARK)) + TRUNCATION_MARK

    if kind == KIND_TOOL_CALL:
        limited["input"] = _limit_input_strings(limited.get("input", {}))

        if _json_size(limited) > MAX_EVENT_BYTES:
            limited["input"] = {"note": "The input of this tool call was too large to be streamed."}

    if _json_size(limited) > MAX_EVENT_BYTES:
        return {"kind": KIND_NOTICE, "level": LEVEL_WARN, "text": f"An event ({kind}) was too large to be streamed."}

    return limited


def _limit_input_strings(value):
    if isinstance(value, str) and _json_size(value) > MAX_TOOL_INPUT_STRING_BYTES:
        return _cut(value, MAX_TOOL_INPUT_STRING_BYTES - _json_size(TRUNCATION_MARK)) + TRUNCATION_MARK
    if isinstance(value, dict):
        return {key: _limit_input_strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_limit_input_strings(item) for item in value]

    return value


def _json_size(value) -> int:
    """Bytes the value takes in the request body. A string counts without its quotes."""

    size = len(json.dumps(value))

    return size - 2 if isinstance(value, str) else size


def _cut(text: str, max_bytes: int) -> str:
    """The longest start of the text whose JSON form fits in max_bytes."""

    low, high = 0, min(len(text), max_bytes)

    while low < high:
        middle = (low + high + 1) // 2

        if _json_size(text[:middle]) <= max_bytes:
            low = middle
        else:
            high = middle - 1

    return text[:low]
