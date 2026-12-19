from abc import ABC, abstractmethod
import json
import os
import subprocess
import threading

from runner.api.storage.agent_data import TaskDataStorage
from runner.events.stream import EventStream
from runner.gcp.gcp_storage import put_object
from runner.git.gitops import GitOps
from runner.model.exit_codes import EXIT_TIMEOUT
from runner.model.task import TaskSpec
from runner.git.identity import GitIdentity
from runner.gcp.gcp_secrets import SecretManager
from runner.util.skills import install_skills

SECRET_NAME_CODING_AGENT_GH_TOKEN = "coding-agent-gh-token"
SECRET_NAME_APE_API_KEY = "agent-coder-ape-api-key"

# How long stop() waits for the agent to exit after SIGTERM before it SIGKILLs it.
STOP_GRACE_SECONDS = 10

# The one and only prompt this container ever issues (docs/concept.md §4.1, issue #5).
# A run implements exactly one GitHub issue: the only thing that varies between runs is
# which issue. Deliberately harness-agnostic and lives here, in the base class, rather
# than in each adapter — see issue #5 for the trade-off that accepts (`/implement` is a
# Claude Code slash command, so one harness's vocabulary sits in the shared layer until
# a second harness needs to phrase it differently).
PROMPT_TEMPLATE = "/implement issue {issue_url}"

class HarnessInit: 
    def __init__(self, taskDataStorage: TaskDataStorage, git: GitOps): 
        self.agent_data_bucket = taskDataStorage.agent_data_bucket_name
        self.trace_object_path = taskDataStorage.trace_filepath
        self.git = git

class Harness(ABC):

    name: str                                   # How the harness is named in the event stream (run.started).
    initialized: bool = False
    _proc: subprocess.Popen | None = None
    harness_config: HarnessInit
    git_identity: GitIdentity | None = None     # Who the agent's commits are from (issue #16). Set by the runner before run_task().
    base_secrets = [
        SECRET_NAME_CODING_AGENT_GH_TOKEN,
        SECRET_NAME_APE_API_KEY,
    ]

    def __init__(self, model: str | None = None): 
        self.model = model

    def set_secrets(self, secrets: dict): 
        self.secrets = secrets

    @abstractmethod
    def get_secrets_names(self) -> list[str]:
        """Return a list of secret names that this harness needs to function.

        An example of secret name is the "claude_token" needed by the harness. 
        Each harness defines its own secret names, and the runner will fetch them from the configured secret manager (e.g., GCP Secret Manager) and provide them to the harness.
        """
        ...
    
    @abstractmethod
    def resolved_model(self) -> str:
        """The model the harness runs with: the one asked for, or the harness's default."""
        ...

    @abstractmethod
    def build_command(self, prompt: str, model: str | None) -> list[str]: 
        ...

    @abstractmethod
    def get_llm_message(self, stdout_line: str) -> str:
        ...

    @abstractmethod
    def to_events(self, stdout_line: str) -> list[dict]:
        """Map one line of the CLI's output to harness-agnostic agent events (kind and kind-specific
        fields, see runner/model/agent_event.py). Raw harness output never leaves the adapter."""
        ...

    @abstractmethod
    def usage(self, stdout_line: str) -> dict | None:
        """What the run cost, if this line reports it."""
        ...

    @abstractmethod
    def build_env(self, secrets: dict) -> dict:
        """Build the environment variables needed to run the harness command.

        This method takes a dictionary of secrets (fetched from the secret manager) and returns a dictionary of environment variables that will be used when running the harness command.
        """
        ...

    def initialize(self, harness_init: HarnessInit) -> "Harness":
        """Perform any necessary initialization for the harness.

        By default, it loads the secrets that this harness needs. 
        This method can be overridden by subclasses to perform any setup or initialization required before running the harness command. 
        """
        project_id = os.environ.get("GCP_PID")
        secrets_manager = SecretManager()

        secrets = {}

        harness_secrets_names = self.get_secrets_names() + self.base_secrets

        # 1. Load secrets from GCP Secrets Manager
        # Parallelize the fetching of secrets from GCP Secret Manager for efficiency.
        for secret_name in harness_secrets_names: 

            try: 
                secret_value = secrets_manager.get_secret(project_id, secret_name)  # type: ignore
                secrets[secret_name] = secret_value

                print(f"Loaded secret '{secret_name}' from GCP Secret Manager.")

            except Exception as e:
                print(f"Failed to fetch secret '{secret_name}' from GCP Secret Manager: {e}")
                raise e

        self.set_secrets(secrets)
        self.harness_config = harness_init

        # Install skills
        install_skills()

        # Set the harness Git Identity
        self.git_identity = self.harness_config.git.lookup_git_identity()

        self.initialized = True

        return self
    
    @staticmethod
    def build_prompt(task: TaskSpec) -> str:
        """Build the harness prompt for one run.

        Fixed by construction — the TaskSpec carries an issue URL, not instructions,
        so there is exactly one shape of prompt this container can issue (issue #5).
        """

        return PROMPT_TEMPLATE.format(issue_url=task.issue_url)

    def run_task(self, task: TaskSpec, events: EventStream, workdir: str | None = None, timeout_seconds: float | None = None) -> int:
        """Run the task in a subprocess, streaming output to stdout and
        collecting every raw stdout line into a trace.

        workdir is where the harness CLI actually operates — the freshly
        cloned repo (GitOps.local_path), not this process's own cwd. Passed
        straight through to subprocess.Popen's cwd, which is what decides a
        CLI's project root; it's scoped to the child process only, so this
        runner's own working directory is never touched. Left as None for
        callers with no repo to operate on (e.g. tests), matching Popen's own
        default of inheriting the caller's cwd.

        Each line is also mapped to agent events, published on the run's event stream so that the
        run can be followed live (best effort: a line that fails to map is skipped).

        If timeout_seconds is given and elapses first, the agent subprocess is stopped
        and EXIT_TIMEOUT is returned (the trace collected so far is still written).

        If trace_bucket and trace_object are given, the trace is uploaded to
        GCS as a JSON array once the process exits. Writing the trace is
        best-effort: a failure to write it is logged but never changes the
        run's exit code — losing the trace is not the same kind of failure as
        losing the actual work.
        """

        if not self.initialized:
            raise ValueError("Harness has not been initialized. Please call initialize() before running the command.")

        # General env vars, harness-agnostic
        agnostic_env = {
            "GH_TOKEN": self.secrets[SECRET_NAME_CODING_AGENT_GH_TOKEN],
            **(self.git_identity.to_env() if self.git_identity else {}),
        }

        env = {**os.environ, **self.build_env(self.secrets), **agnostic_env}

        # Build the command to run the harness.
        # This is specific to the chosen harness implementation (e.g., Claude, GPT, etc.) and is defined in the subclass.
        command = self.build_command(self.build_prompt(task), self.model)

        trace: list = []
        timed_out = threading.Event()
        timer: threading.Timer | None = None

        try:
            # Start the process
            proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=workdir)
            self._proc = proc

            if timeout_seconds is not None:
                timer = threading.Timer(timeout_seconds, lambda: (timed_out.set(), self.stop()))
                timer.daemon = True
                timer.start()

            with proc.stdout as stdout: # type: ignore

                for line in stdout:
                    trace.append(self._trace_entry(line))
                    self._publish_events(line, events)

                    msg = self.get_llm_message(line)
                    if msg:
                        print(msg, flush=True)

            exit_code = proc.wait()

        except subprocess.CalledProcessError as e:
            print(f"Command '{' '.join(command)}' failed with exit code {e.returncode}")
            print(f"Error output: {e.stderr}")
            exit_code = e.returncode

        finally:
            if timer is not None:
                timer.cancel()

        # Write the trace to the target bucket
        self._write_trace(trace, self.harness_config.agent_data_bucket, self.harness_config.trace_object_path)

        if timed_out.is_set():
            print(f"Task timed out after {timeout_seconds}s: the agent was stopped.", flush=True)

            return EXIT_TIMEOUT

        return exit_code

    def stop(self) -> None:
        """Stop the running agent subprocess: SIGTERM, then SIGKILL if it ignores it.

        Safe to call from a signal handler or another thread, and when nothing is running.
        """

        proc = self._proc

        if proc is None or proc.poll() is not None:
            return

        proc.terminate()

        try:
            proc.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _publish_events(self, stdout_line: str, events: EventStream) -> None:
        try:
            for event in self.to_events(stdout_line):
                events.publish(event)

            usage = self.usage(stdout_line)

            if usage is not None:
                events.record_usage(usage)

        except Exception as e:
            print(f"Could not map a line of the agent's output to events: {e}", flush=True)

    @staticmethod
    def _trace_entry(stdout_line: str) -> dict:
        """Parse one raw stdout line for the trace, without ever losing it."""

        stripped = stdout_line.rstrip("\n")

        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return {"raw": stripped}

    @staticmethod
    def _write_trace(trace: list, bucket: str | None, object_name: str | None) -> None:
        if not bucket or not object_name:
            return

        try:
            put_object(bucket, object_name, json.dumps(trace))
        except Exception as e:
            print(f"Failed to write trace to gs://{bucket}/{object_name}: {e}")