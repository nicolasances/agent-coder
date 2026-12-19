import io
import json
import urllib.error

import pytest

import runner.api.ape_tasks as ape_tasks
from runner.api.ape_tasks import ApeTasksClient, AppendResult


@pytest.fixture
def client(monkeypatch) -> ApeTasksClient:
    monkeypatch.setenv("GCP_PID", "test-project")
    monkeypatch.setenv("APE_TASKS_API_URL", "https://ape.example/apetasks/")
    monkeypatch.setattr(ape_tasks.SecretManager, "get_secret", lambda self, project_id, secret_id: "the-api-key")

    return ApeTasksClient()


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("url", code, "error", {}, io.BytesIO(b"problem"))  # type: ignore


def test_posts_the_batch_to_the_task_events_endpoint_with_the_api_key(client, monkeypatch):
    requests = []
    monkeypatch.setattr(ape_tasks.urllib.request, "urlopen", lambda request, timeout: requests.append(request) or FakeResponse())

    result = client.append_events("2026.12.19-abc", [{"kind": "text", "text": "hi"}])

    assert result == AppendResult.ACCEPTED
    assert requests[0].full_url == "https://ape.example/apetasks/tasks/2026.12.19-abc/events"
    assert requests[0].get_header("Authorization") == "Bearer the-api-key"
    assert json.loads(requests[0].data) == {"events": [{"kind": "text", "text": "hi"}]}


@pytest.mark.parametrize("code, expected", [
    (400, AppendResult.REJECTED),
    (413, AppendResult.REJECTED),
    (401, AppendResult.REFUSED),
    (403, AppendResult.REFUSED),
    (404, AppendResult.REFUSED),
    (500, AppendResult.FAILED_TEMPORARILY),
    (503, AppendResult.FAILED_TEMPORARILY),
])
def test_http_errors_are_classified(client, monkeypatch, code, expected):
    def fail(request, timeout):
        raise http_error(code)

    monkeypatch.setattr(ape_tasks.urllib.request, "urlopen", fail)

    assert client.append_events("t", [{"kind": "text", "text": "hi"}]) == expected


def test_network_errors_are_temporary(client, monkeypatch):
    def fail(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(ape_tasks.urllib.request, "urlopen", fail)

    assert client.append_events("t", [{"kind": "text", "text": "hi"}]) == AppendResult.FAILED_TEMPORARILY


def test_the_api_key_is_never_logged(client, monkeypatch, capsys):
    def fail(request, timeout):
        raise http_error(403)

    monkeypatch.setattr(ape_tasks.urllib.request, "urlopen", fail)

    client.append_events("t", [{"kind": "text", "text": "hi"}])

    assert "the-api-key" not in capsys.readouterr().out
