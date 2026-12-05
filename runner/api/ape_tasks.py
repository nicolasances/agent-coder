"""Client for ape-tasks' task status updates (docs/features/task-status-updates.md).

Deliberately a direct HTTP client, not behind an EventSink seam (docs/concept.md §3.4).
Reporting is best effort: a failed call is logged and never raised, so it can neither
change the exit code of a run nor the ack/nack decision.
"""

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

STATUS_STARTED = "STARTED"
STATUS_COMPLETED = "COMPLETED"
STATUS_ERRORED = "ERRORED"

DEFAULT_TIMEOUT_SECONDS = 10

ENV_APE_TASKS_API_URL = "APE_TASKS_API_URL"


def ape_tasks_api_url() -> str:
    """Base URL of ape-tasks, including /apetasks. Missing is a configuration error (exit 30)."""

    url = os.environ.get(ENV_APE_TASKS_API_URL)

    if not url:
        raise RuntimeError(f"Environment variable {ENV_APE_TASKS_API_URL} is not set.")

    return url


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ApeTasksClient:

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def post_update(self, task_id: str, status: str, payload: dict, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> bool:
        """POST one status update. One attempt, no retries. Returns whether it was accepted."""

        url = f"{self.base_url}/tasks/{task_id}/updates"
        body = json.dumps({"status": status, "payload": payload}).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"})

        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds):
                pass

        except urllib.error.HTTPError as e:
            print(f"ape-tasks update '{status}' for task '{task_id}' failed: HTTP {e.code} {e.read().decode(errors='replace')}", flush=True)

            return False

        except Exception as e:
            print(f"ape-tasks update '{status}' for task '{task_id}' failed: {e}", flush=True)

            return False

        print(f"Posted ape-tasks update '{status}' for task '{task_id}'.", flush=True)

        return True
