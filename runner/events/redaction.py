"""Redaction of agent events before they leave the pod (docs/features/F01-agent-reasoning-stream.md §4.6).

ape-tasks stores events as received, so the agent masks what it knows to be secret: the values of
every secret it loaded, well-known token shapes as a safety net, and what goes in or out of .env files.
"""

import re
from typing import Callable

from runner.gcp.gcp_secrets import SecretManager
from runner.model.agent_event import KIND_TOOL_CALL, KIND_TOOL_RESULT

REDACTED = "[REDACTED]"

# Shorter values would mask ordinary words: no real secret is this short.
MIN_SECRET_LENGTH = 8

TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]

# A .env file named anywhere in a string: a path, or a word in a shell command.
DOTENV_PATTERN = re.compile(r"(^|[\s/'\"=])\.env(\.[\w.-]+)?(?=$|[\s'\";|&)])")

# The scheme is kept, so that a reader still understands what was there.
BEARER_PATTERN = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*")


class Redactor:
    """Redacts the events of one run, in the order they are produced: a tool result is masked when
    the tool call it answers touched a .env file."""

    def __init__(self, secret_values: Callable[[], list[str]] | None = None):
        # Read at each call: secrets are loaded during the run, after the stream starts.
        self.secret_values = secret_values or SecretManager().loaded_values
        self._dotenv_calls: set[str] = set()

    def redact(self, event: dict) -> dict:
        """Return a copy of the event with every secret in its string values masked."""

        secrets = sorted((value for value in self.secret_values() if len(value) >= MIN_SECRET_LENGTH), key=len, reverse=True)

        return self._redact_dotenv(self._redact_value(event, secrets))

    def _redact_dotenv(self, event: dict) -> dict:
        kind = event.get("kind")

        if kind == KIND_TOOL_CALL and self._mentions_dotenv(event.get("input")):
            self._dotenv_calls.add(event.get("toolCallId"))

            # The path or the command stays readable, what is written goes
            return {**event, "input": self._mask_all_but_dotenv_mentions(event.get("input"))}

        if kind == KIND_TOOL_RESULT and event.get("toolCallId") in self._dotenv_calls:
            return {**event, "content": REDACTED}

        return event

    def _mentions_dotenv(self, value) -> bool:
        if isinstance(value, str):
            return DOTENV_PATTERN.search(value) is not None
        if isinstance(value, dict):
            return any(self._mentions_dotenv(item) for item in value.values())
        if isinstance(value, list):
            return any(self._mentions_dotenv(item) for item in value)

        return False

    def _mask_all_but_dotenv_mentions(self, value):
        if isinstance(value, str):
            return value if DOTENV_PATTERN.search(value) else REDACTED
        if isinstance(value, dict):
            return {key: self._mask_all_but_dotenv_mentions(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._mask_all_but_dotenv_mentions(item) for item in value]

        return value

    def _redact_value(self, value, secrets: list[str]):
        if isinstance(value, str):
            return self._redact_text(value, secrets)
        if isinstance(value, dict):
            return {key: self._redact_value(item, secrets) for key, item in value.items()}
        if isinstance(value, list):
            return [self._redact_value(item, secrets) for item in value]

        return value

    @staticmethod
    def _redact_text(text: str, secrets: list[str]) -> str:
        for secret in secrets:
            text = text.replace(secret, REDACTED)

        for pattern in TOKEN_PATTERNS:
            text = pattern.sub(REDACTED, text)

        return BEARER_PATTERN.sub(lambda match: f"{match.group(1)}{REDACTED}", text)
