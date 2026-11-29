import json

import pytest

from runner.git.identity import GitIdentity, lookup_git_identity


def gh_returning(user: dict):
    """A fake `gh` runner that answers `gh api user` with the given user and records the call."""

    calls = []

    def run_gh(args: list[str]) -> str:
        calls.append(args)

        return json.dumps(user)

    run_gh.calls = calls  # type: ignore[attr-defined]

    return run_gh


def test_the_identity_is_looked_up_with_gh_api_user():
    run_gh = gh_returning({"id": 42, "login": "octocat", "name": "The Octocat", "email": "octo@example.com"})

    lookup_git_identity(run_gh)

    assert run_gh.calls == [["api", "user"]]  # type: ignore[attr-defined]


def test_the_name_is_the_accounts_name():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": "The Octocat", "email": None}))

    assert identity.name == "The Octocat"


def test_the_name_falls_back_to_the_login_when_the_account_has_no_name():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": None, "email": None}))

    assert identity.name == "octocat"


def test_the_name_falls_back_to_the_login_when_the_name_is_blank():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": "   ", "email": None}))

    assert identity.name == "octocat"


def test_the_email_is_the_accounts_public_email_when_set():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": "The Octocat", "email": "octo@example.com"}))

    assert identity.email == "octo@example.com"


def test_the_email_falls_back_to_the_github_noreply_address_when_there_is_no_public_email():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": "The Octocat", "email": None}))

    assert identity.email == "42+octocat@users.noreply.github.com"


def test_the_email_falls_back_to_the_noreply_address_when_the_public_email_is_blank():
    identity = lookup_git_identity(gh_returning({"id": 42, "login": "octocat", "name": "The Octocat", "email": ""}))

    assert identity.email == "42+octocat@users.noreply.github.com"


def test_a_failing_gh_call_propagates_so_the_run_aborts():
    def failing_gh(args: list[str]) -> str:
        raise RuntimeError("gh api user failed with exit code 1: HTTP 401")

    with pytest.raises(RuntimeError):
        lookup_git_identity(failing_gh)


def test_a_response_that_is_not_json_raises():
    with pytest.raises(ValueError):
        lookup_git_identity(lambda args: "<html>oops</html>")


def test_a_response_without_a_login_raises():
    with pytest.raises(ValueError):
        lookup_git_identity(gh_returning({"id": 42, "name": "The Octocat"}))


def test_a_response_without_an_id_raises():
    with pytest.raises(ValueError):
        lookup_git_identity(gh_returning({"login": "octocat", "name": "The Octocat"}))


def test_the_identity_becomes_both_author_and_committer_env_vars():
    identity = GitIdentity(name="The Octocat", email="octo@example.com")

    assert identity.to_env() == {
        "GIT_AUTHOR_NAME": "The Octocat",
        "GIT_AUTHOR_EMAIL": "octo@example.com",
        "GIT_COMMITTER_NAME": "The Octocat",
        "GIT_COMMITTER_EMAIL": "octo@example.com",
    }
