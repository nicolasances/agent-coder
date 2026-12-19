"""Redaction of agent events before they leave the pod (docs/features/F01-agent-reasoning-stream.md §4.6).

ape-tasks stores events as received, so the agent masks what it knows to be secret: the values of
every secret it loaded, plus well-known token shapes as a safety net.
"""

import re
from typing import Callable

from runner.gcp.gcp_secrets import SecretManager

REDACTED = "[REDACTED]"

# Shorter values would mask ordinary words: no real secret is this short.
MIN_SECRET_LENGTH = 8

TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]

# The scheme is kept, so that a reader still understands what was there.
BEARER_PATTERN = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*")


class Redactor:

    def __init__(self, secret_values: Callable[[], list[str]] | None = None):
        # Read at each call: secrets are loaded during the run, after the stream starts.
        self.secret_values = secret_values or SecretManager().loaded_values

    def redact(self, event: dict) -> dict:
        """Return a copy of the event with every secret in its string values masked."""

        secrets = sorted((value for value in self.secret_values() if len(value) >= MIN_SECRET_LENGTH), key=len, reverse=True)

        return self._redact_value(event, secrets)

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
