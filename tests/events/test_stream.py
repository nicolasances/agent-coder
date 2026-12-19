import json
import threading
import time

from runner.api.ape_tasks import AppendResult
from runner.events.redaction import REDACTED, Redactor
from runner.events.stream import EventStream
from runner.model.exit_codes import EXIT_OK, EXIT_TASK_FAILED, EXIT_TIMEOUT, EXIT_SIGTERM


class FakeApe:
    """Records every batch posted. Answers with the scripted results, then ACCEPTED."""

    def __init__(self, results: list[AppendResult] | None = None, block: threading.Event | None = None):
        self.batches: list[list[dict]] = []
        self.results = list(results or [])
        self.block = block

    def append_events(self, task_id: str, events: list[dict]) -> AppendResult:
        if self.block is not None:
            self.block.wait()

        self.task_id = task_id
        self.batches.append(events)

        return self.results.pop(0) if self.results else AppendResult.ACCEPTED

    def sent(self) -> list[dict]:
        """Every event accepted, in order (a retried batch counts once)."""
        return [event for batch in self.batches for event in batch]


def new_stream(ape, **kwargs) -> EventStream:
    options = {"batch_interval_seconds": 0.01, "retry_delays_seconds": (0, 0, 0), "redactor": Redactor(lambda: [])}
    options.update(kwargs)

    return EventStream("2026.12.19-abc", ape=ape, **options)


# ------------------------------------------------------------------------------------------------------
# Run lifecycle
# ------------------------------------------------------------------------------------------------------

def test_run_started_is_the_first_event_with_seq_zero():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_started("coder", "claude-code", "sonnet")
    stream.close(2)

    first = ape.sent()[0]
    assert first["kind"] == "run.started"
    assert first["seq"] == 0
    assert first["agentType"] == "coder"
    assert first["harness"] == "claude-code"
    assert first["model"] == "sonnet"
    assert ape.task_id == "2026.12.19-abc"


def test_every_event_carries_the_run_id_and_a_utc_timestamp():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_started("coder", "claude-code", "sonnet")
    stream.publish({"kind": "text", "text": "hello"})
    stream.close(2)

    for event in ape.sent():
        assert event["runId"] == stream.run_id
        assert event["ts"].endswith("Z")


def test_each_stream_has_its_own_run_id():
    assert new_stream(FakeApe()).run_id != new_stream(FakeApe()).run_id


def test_seq_goes_up_by_one_per_event():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_started("coder", "claude-code", "sonnet")
    stream.publish({"kind": "thinking", "text": "a"})
    stream.publish({"kind": "text", "text": "b"})
    stream.close(2)

    assert [event["seq"] for event in ape.sent()] == [0, 1, 2]


def test_run_ended_ok_carries_exit_code_and_its_name_without_a_notice():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_started("coder", "claude-code", "sonnet")
    stream.run_ended(EXIT_OK)
    stream.close(2)

    sent = ape.sent()
    assert [event["kind"] for event in sent] == ["run.started", "run.ended"]
    assert sent[-1]["exitCode"] == EXIT_OK
    assert sent[-1]["outcome"] == "COMPLETED"


def test_run_ended_on_failure_is_preceded_by_an_error_notice_with_the_message():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_ended(EXIT_TASK_FAILED, "git clone failed: boom")
    stream.close(2)

    notice, ended = ape.sent()
    assert notice == {**notice, "kind": "notice", "level": "error", "text": "git clone failed: boom"}
    assert ended["outcome"] == "TASK_FAILED"


def test_failure_notice_falls_back_to_the_exit_code_fixed_message():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_ended(EXIT_TASK_FAILED)
    stream.close(2)

    assert ape.sent()[0]["text"] == "The agent could not complete the task."


def test_timeout_and_sigterm_notices_are_warnings():
    for exit_code in (EXIT_TIMEOUT, EXIT_SIGTERM):
        ape = FakeApe()
        stream = new_stream(ape)

        stream.start()
        stream.run_ended(exit_code)
        stream.close(2)

        assert ape.sent()[0]["level"] == "warn"


def test_run_ended_is_sent_only_once():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_ended(EXIT_OK)
    stream.run_ended(EXIT_TASK_FAILED)
    stream.close(2)

    assert [event["kind"] for event in ape.sent()] == ["run.ended"]


def test_nothing_is_published_after_run_ended():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.run_ended(EXIT_OK)
    stream.publish({"kind": "text", "text": "late"})
    stream.close(2)

    assert ape.sent()[-1]["kind"] == "run.ended"


def test_run_ended_carries_the_recorded_usage():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.record_usage({"input_tokens": 10})
    stream.run_ended(EXIT_OK)
    stream.close(2)

    assert ape.sent()[-1]["usage"] == {"input_tokens": 10}


def test_info_notice():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.notice("info", "An open PR already exists")
    stream.close(2)

    assert ape.sent()[0]["kind"] == "notice"
    assert ape.sent()[0]["level"] == "info"


# ------------------------------------------------------------------------------------------------------
# Redaction
# ------------------------------------------------------------------------------------------------------

def test_events_are_redacted_before_they_are_sent():
    ape = FakeApe()
    stream = new_stream(ape, redactor=Redactor(lambda: ["very-secret-token"]))

    stream.start()
    stream.publish({"kind": "text", "text": "token very-secret-token"})
    stream.close(2)

    assert ape.sent()[0]["text"] == f"token {REDACTED}"


def test_the_run_id_is_never_redacted_by_a_pattern():
    ape = FakeApe()
    stream = new_stream(ape, redactor=Redactor(lambda: []))

    stream.start()
    stream.publish({"kind": "text", "text": "x"})
    stream.close(2)

    assert ape.sent()[0]["runId"] == stream.run_id


# ------------------------------------------------------------------------------------------------------
# Batching
# ------------------------------------------------------------------------------------------------------

def test_batches_hold_at_most_200_events():
    ape = FakeApe()
    stream = new_stream(ape)

    for i in range(450):
        stream.publish({"kind": "text", "text": str(i)})

    stream.start()
    stream.close(5)

    assert [len(batch) for batch in ape.batches] == [200, 200, 50]


def test_batches_stay_under_the_body_size_limit():
    ape = FakeApe()
    stream = new_stream(ape)

    for i in range(10):
        stream.publish({"kind": "text", "text": "x" * 20_000})

    stream.start()
    stream.close(5)

    assert len(ape.batches) > 1
    assert all(len(json.dumps({"events": batch})) < 90 * 1024 for batch in ape.batches)
    assert len(ape.sent()) == 10


def test_events_are_sent_in_seq_order_across_batches():
    ape = FakeApe()
    stream = new_stream(ape)

    for i in range(450):
        stream.publish({"kind": "text", "text": str(i)})

    stream.start()
    stream.close(5)

    assert [event["seq"] for event in ape.sent()] == list(range(450))


def test_events_are_sent_while_the_run_goes_on():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.publish({"kind": "text", "text": "live"})

    assert wait_until(lambda: len(ape.sent()) == 1)

    stream.close(2)


# ------------------------------------------------------------------------------------------------------
# Queue and failures
# ------------------------------------------------------------------------------------------------------

def test_new_events_are_dropped_when_the_queue_is_full_and_leave_a_seq_gap():
    ape = FakeApe()
    stream = new_stream(ape, queue_size=2)

    stream.publish({"kind": "text", "text": "0"})
    stream.publish({"kind": "text", "text": "1"})
    stream.publish({"kind": "text", "text": "dropped"})
    stream.start()

    assert wait_until(lambda: len(ape.sent()) == 2)

    stream.publish({"kind": "text", "text": "3"})
    stream.close(2)

    assert [event["seq"] for event in ape.sent()] == [0, 1, 3]


def test_temporary_failures_are_retried_with_the_same_batch():
    ape = FakeApe([AppendResult.FAILED_TEMPORARILY, AppendResult.FAILED_TEMPORARILY])
    stream = new_stream(ape)

    stream.publish({"kind": "text", "text": "a"})
    stream.start()
    stream.close(2)

    assert len(ape.batches) == 3
    assert ape.batches[0] == ape.batches[1] == ape.batches[2]


def test_a_batch_is_dropped_after_three_retries():
    ape = FakeApe([AppendResult.FAILED_TEMPORARILY] * 4)
    stream = new_stream(ape)

    stream.publish({"kind": "text", "text": "a"})
    stream.start()

    assert wait_until(lambda: len(ape.batches) == 4)

    stream.publish({"kind": "text", "text": "b"})
    stream.close(2)

    assert len(ape.batches) == 5
    assert [event["text"] for event in ape.batches[-1]] == ["b"]


def test_a_rejected_batch_is_not_retried():
    ape = FakeApe([AppendResult.REJECTED])
    stream = new_stream(ape)

    stream.publish({"kind": "text", "text": "a"})
    stream.start()
    stream.close(2)

    assert len(ape.batches) == 1


def test_a_refused_call_switches_streaming_off_for_the_run():
    ape = FakeApe([AppendResult.REFUSED])
    stream = new_stream(ape)

    stream.publish({"kind": "text", "text": "a"})
    stream.start()

    assert wait_until(lambda: len(ape.batches) == 1)

    stream.publish({"kind": "text", "text": "b"})
    stream.run_ended(EXIT_OK)
    stream.close(2)

    assert len(ape.batches) == 1


def test_close_never_waits_longer_than_its_timeout():
    never = threading.Event()
    ape = FakeApe(block=never)
    stream = new_stream(ape)

    stream.start()
    stream.publish({"kind": "text", "text": "stuck"})

    started = time.monotonic()
    stream.close(0.2)

    assert time.monotonic() - started < 1


def test_close_without_start_does_not_fail():
    new_stream(FakeApe()).close(0.1)


def test_a_raising_client_never_reaches_the_caller():
    class RaisingApe(FakeApe):
        def append_events(self, task_id, events):
            raise RuntimeError("boom")

    stream = new_stream(RaisingApe())

    stream.start()
    stream.publish({"kind": "text", "text": "a"})
    stream.close(1)


def wait_until(condition, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if condition():
            return True

        time.sleep(0.01)

    return False


def test_events_are_size_limited_before_they_are_sent():
    ape = FakeApe()
    stream = new_stream(ape)

    stream.start()
    stream.publish({"kind": "tool_result", "toolCallId": "t", "isError": False, "content": "x" * 50_000})
    stream.close(2)

    assert ape.sent()[0]["truncated"] is True
