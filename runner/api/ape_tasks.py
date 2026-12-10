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
from runner.gcp.gcp_secrets import SecretManager
from runner.model.exit_codes import exit_code_info
from runner.model.task import TaskSpec

STATUS_STARTED = "STARTED"
STATUS_COMPLETED = "COMPLETED"
STATUS_ERRORED = "ERRORED"

DEFAULT_TIMEOUT_SECONDS = 10
SECRET_NAME_APE_API_KEY = "agent-coder-ape-api-key"
ENV_APE_TASKS_API_URL = "APE_TASKS_API_URL"

def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

class ApeTasksClient:

    def __init__(self):
        self.gcp_pid = os.environ.get("GCP_PID")
        url = os.environ.get(ENV_APE_TASKS_API_URL)

        if not self.gcp_pid: 
            raise RuntimeError("Environment variable GCP_PID is not set.")
        if not url:
            raise RuntimeError(f"Environment variable {ENV_APE_TASKS_API_URL} is not set.")

        self.base_url = url.rstrip("/")
        self.api_key = SecretManager().get_secret(self.gcp_pid, SECRET_NAME_APE_API_KEY)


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

    def report_started(self, task_id: str) -> None:
        """Post STARTED. Best effort: the client logs a failure and never raises."""
        self.post_update(task_id, STATUS_STARTED, {"timestamp": utc_timestamp()})

    def report_errored(self, task_id: str, exit_code: int, message: str | None = None, **kwargs) -> None:
        """Post ERRORED with the name of the exit code as errorCode. Without a message, the exit code's fixed one is sent.
        Best effort: the client logs a failure and never raises."""

        info = exit_code_info(exit_code)

        self.post_update(task_id, STATUS_ERRORED, {"timestamp": utc_timestamp(), "errorCode": info.name, "errorMessage": message or info.message}, **kwargs)

    def report_completed(self, task_id: str, task: TaskSpec, pr_url: str) -> None:
        self.post_update(task_id, STATUS_COMPLETED, {"timestamp": utc_timestamp(), "info": {"issueURL": task.issue_url, "repoURL": task.repo_url, "prURL": pr_url}})
