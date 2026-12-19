"""The run's live event stream to ape-tasks (docs/features/F01-agent-reasoning-stream.md §4.1, §4.5).

Producing an event only puts it on a bounded queue: a background thread posts what is queued in
batches. Streaming is best effort: it never blocks the run, never raises into it, and never changes
its exit code.
"""

import json
import queue
import threading
import uuid
from datetime import datetime, timezone

from runner.api.ape_tasks import ApeTasksClient, AppendResult
from runner.events.limits import limit_size
from runner.events.redaction import Redactor
from runner.model.agent_event import KIND_NOTICE, KIND_RUN_ENDED, KIND_RUN_STARTED, LEVEL_ERROR, LEVEL_WARN
from runner.model.exit_codes import EXIT_OK, EXIT_SIGTERM, EXIT_TIMEOUT, exit_code_info

QUEUE_SIZE = 1000
BATCH_INTERVAL_SECONDS = 0.5
RETRY_DELAYS_SECONDS = (1, 2, 4)

# ape-tasks' limits are 200 events and (in practice) 100 KB per body: keep a margin on the size.
MAX_BATCH_EVENTS = 200
MAX_BATCH_BYTES = 90 * 1024

# Endings that aren't the agent's or the runner's fault: the viewer is warned, not alarmed.
WARN_EXIT_CODES = (EXIT_TIMEOUT, EXIT_SIGTERM)


def event_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventStream:
    """The events of one run of a task. Thread-safe: events can be produced from any thread."""

    def __init__(self, task_id: str, ape: ApeTasksClient | None = None, redactor: Redactor | None = None, batch_interval_seconds: float = BATCH_INTERVAL_SECONDS, retry_delays_seconds: tuple = RETRY_DELAYS_SECONDS, queue_size: int = QUEUE_SIZE):
        self.ape = ape or ApeTasksClient()
        self.task_id = task_id
        self.run_id = str(uuid.uuid4())
        self.redactor = redactor or Redactor()
        self.batch_interval_seconds = batch_interval_seconds
        self.retry_delays_seconds = retry_delays_seconds

        self._queue: queue.Queue = queue.Queue(maxsize=queue_size)
        self._lock = threading.RLock()
        self._seq = 0
        self._ended = False
        self._usage: dict | None = None
        self._dropped = 0

        # Only touched by the sender thread
        self._carry: dict | None = None
        self._refused = False

        self._closing = threading.Event()
        self._abort = threading.Event()
        self._thread = threading.Thread(target=self._send_loop, daemon=True)

    # --------------------------------------------------------------------------------------------
    # Producing events
    # --------------------------------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def run_started(self, agent_type: str, harness: str, model: str | None) -> None:
        event = {"kind": KIND_RUN_STARTED, "agentType": agent_type, "harness": harness}

        if model:
            event["model"] = model

        self.publish(event)

    def notice(self, level: str, text: str) -> None:
        self.publish({"kind": KIND_NOTICE, "level": level, "text": text})

    def publish(self, event: dict) -> None:
        """Queue one event (its kind and kind-specific fields). Ignored once the run has ended."""

        with self._lock:
            if not self._ended:
                self._produce(event)

    def record_usage(self, usage: dict) -> None:
        """What the run cost, as the harness reports it. Sent with run.ended."""

        with self._lock:
            self._usage = usage

    def run_ended(self, exit_code: int, message: str | None = None) -> None:
        """End the run: a notice when it didn't succeed, then run.ended. Only the first call counts.

        The notice carries the message when there is one (an exception's text), otherwise the exit code's fixed sentence.
        """

        info = exit_code_info(exit_code)

        with self._lock:
            if self._ended:
                return

            if exit_code != EXIT_OK:
                self._produce({"kind": KIND_NOTICE, "level": LEVEL_WARN if exit_code in WARN_EXIT_CODES else LEVEL_ERROR, "text": message or info.message})

            ended = {"kind": KIND_RUN_ENDED, "exitCode": exit_code, "outcome": info.name}

            if self._usage is not None:
                ended["usage"] = self._usage

            self._produce(ended)
            self._ended = True

    def close(self, timeout_seconds: float) -> None:
        """Send what is still queued, for at most timeout_seconds, then stop. What isn't sent by then is dropped."""

        if not self._thread.is_alive():
            return

        self._closing.set()
        self._thread.join(timeout_seconds)

        if self._thread.is_alive():
            self._abort.set()
            print(f"Event stream: gave up sending the remaining events after {timeout_seconds}s.", flush=True)

    def _produce(self, event: dict) -> None:
        """Redact, limit, stamp and queue. A seq is used up even when the event is dropped, so the gap shows."""

        stamped = {"runId": self.run_id, "seq": self._seq, "ts": event_timestamp(), **limit_size(self.redactor.redact(event))}
        self._seq += 1

        try:
            self._queue.put_nowait(stamped)

        except queue.Full:
            if self._dropped == 0:
                print("Event stream: the queue is full, new events are dropped.", flush=True)

            self._dropped += 1

    # --------------------------------------------------------------------------------------------
    # Sending (background thread)
    # --------------------------------------------------------------------------------------------

    def _send_loop(self) -> None:
        while True:
            closing = self._closing.wait(self.batch_interval_seconds)

            self._send_queued()

            if closing or self._abort.is_set():
                return

    def _send_queued(self) -> None:
        while not self._abort.is_set():
            batch = self._next_batch()

            if not batch:
                return

            if not self._refused:
                self._send(batch)

    def _next_batch(self) -> list[dict]:
        """The oldest queued events that fit in one batch, in seq order."""

        batch: list[dict] = []
        size = len(json.dumps({"events": []}))

        while len(batch) < MAX_BATCH_EVENTS:
            event = self._take()

            if event is None:
                break

            event_size = len(json.dumps(event)) + len(", ")

            if batch and size + event_size > MAX_BATCH_BYTES:
                self._carry = event
                break

            batch.append(event)
            size += event_size

        return batch

    def _take(self) -> dict | None:
        if self._carry is not None:
            event, self._carry = self._carry, None

            return event

        try:
            return self._queue.get_nowait()

        except queue.Empty:
            return None

    def _send(self, batch: list[dict]) -> None:
        """Post one batch, retrying temporary failures. The same batch is resent: ape-tasks drops duplicates by runId and seq."""

        for delay in (0, *self.retry_delays_seconds):
            if delay and self._abort.wait(delay):
                return

            result = self._append(batch)

            if result == AppendResult.ACCEPTED:
                return

            if result == AppendResult.REJECTED:
                print(f"Event stream: a batch of {len(batch)} events was rejected and dropped.", flush=True)
                return

            if result == AppendResult.REFUSED:
                print("Event stream: ape-tasks refused the events, streaming is off for the rest of the run.", flush=True)
                self._refused = True
                return

        print(f"Event stream: a batch of {len(batch)} events was dropped after {len(self.retry_delays_seconds)} retries.", flush=True)

    def _append(self, batch: list[dict]) -> AppendResult:
        try:
            return self.ape.append_events(self.task_id, batch)

        except Exception as e:
            print(f"Event stream: sending a batch raised: {e}", flush=True)

            return AppendResult.FAILED_TEMPORARILY
