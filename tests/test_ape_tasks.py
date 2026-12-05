import io
import json
import urllib.error
from unittest.mock import patch

from runner.api.ape_tasks import ApeTasksClient, utc_timestamp

URL = "https://example.com/apetasks"


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b"{}"


def capturing_urlopen(captured: list):
    def fake_urlopen(request, timeout=None):
        captured.append((request, timeout))

        return FakeResponse()

    return fake_urlopen


def test_an_update_is_posted_to_the_task_updates_endpoint_with_a_bearer_api_key():
    captured = []
    client = ApeTasksClient(URL, "key-1")

    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=capturing_urlopen(captured)):
        client.post_update("t1", "STARTED", {"timestamp": "2026-11-29T14:03:12Z"})

    request, _ = captured[0]
    assert request.full_url == f"{URL}/tasks/t1/updates"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer key-1"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data) == {"status": "STARTED", "payload": {"timestamp": "2026-11-29T14:03:12Z"}}


def test_a_trailing_slash_on_the_base_url_does_not_double_up():
    captured = []

    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=capturing_urlopen(captured)):
        ApeTasksClient(URL + "/", "key-1").post_update("t1", "STARTED", {})

    assert captured[0][0].full_url == f"{URL}/tasks/t1/updates"


def test_the_default_timeout_is_ten_seconds_and_can_be_shortened():
    captured = []

    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=capturing_urlopen(captured)):
        ApeTasksClient(URL, "k").post_update("t1", "STARTED", {})
        ApeTasksClient(URL, "k").post_update("t1", "ERRORED", {}, timeout_seconds=5)

    assert captured[0][1] == 10
    assert captured[1][1] == 5


def test_a_successful_update_returns_true():
    with patch("runner.api.ape_tasks.urllib.request.urlopen", return_value=FakeResponse()):
        assert ApeTasksClient(URL, "k").post_update("t1", "STARTED", {}) is True


def test_an_http_error_is_logged_with_status_and_body_and_returns_false(capsys):
    error = urllib.error.HTTPError(URL, 409, "Conflict", {}, io.BytesIO(b"Task t1 is COMPLETED, cannot move to STARTED"))  # type: ignore[arg-type]

    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=error):
        result = ApeTasksClient(URL, "k").post_update("t1", "STARTED", {})

    out = capsys.readouterr().out
    assert result is False
    assert "409" in out and "cannot move to STARTED" in out


def test_a_network_error_is_logged_and_never_raised(capsys):
    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=urllib.error.URLError("unreachable")):
        result = ApeTasksClient(URL, "k").post_update("t1", "STARTED", {})

    assert result is False
    assert "unreachable" in capsys.readouterr().out


def test_a_timeout_is_logged_and_never_raised():
    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
        assert ApeTasksClient(URL, "k").post_update("t1", "STARTED", {}) is False


def test_the_api_key_is_never_logged(capsys):
    with patch("runner.api.ape_tasks.urllib.request.urlopen", side_effect=urllib.error.URLError("boom")):
        ApeTasksClient(URL, "super-secret-key").post_update("t1", "STARTED", {})

    assert "super-secret-key" not in capsys.readouterr().out


def test_the_timestamp_is_iso_8601_utc_with_a_z_suffix():
    import re

    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", utc_timestamp())
