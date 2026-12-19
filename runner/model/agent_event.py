"""The vocabulary of the agent reasoning stream (docs/features/F01-agent-reasoning-stream.md §4.2).

Owned by ape-tasks (its F03 §5.1): ape-tasks rejects any other kind, and any field that does not
belong to an event's kind.
"""

KIND_RUN_STARTED = "run.started"
KIND_THINKING = "thinking"
KIND_TEXT = "text"
KIND_TOOL_CALL = "tool_call"
KIND_TOOL_RESULT = "tool_result"
KIND_NOTICE = "notice"
KIND_RUN_ENDED = "run.ended"

LEVEL_INFO = "info"
LEVEL_WARN = "warn"
LEVEL_ERROR = "error"
