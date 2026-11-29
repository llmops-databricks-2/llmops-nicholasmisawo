"""Tests for releasing the agent as a Databricks App: grants, the deploy lifecycle, calling it and reading answers."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from databricks.sdk.service.apps import ComputeState

from fcr_curator.app_release import (
    APP_COMMAND,
    app_secret_grants,
    deploy_app,
    grant_app_secret_access,
    read_uc_secret,
    response_answer,
    runtime_credentials,
    stop_app,
    wait_until_serving,
)
from fcr_curator.config import ProjectConfig

CONFIG = ProjectConfig.from_yaml("project_config.yml", "dev")
APP = "fcr-nicholasmisawo-dev"


class FakeApi:
    """Records REST calls, answering secret reads with a value named after the secret."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def do(self, method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        """Record the call; a secret GET returns its name as its value, a permissions GET no privileges."""
        self.calls.append((method, path, query or body or {}))
        if method == "GET" and "/permissions/" in path:
            return {"privilege_assignments": []}
        return {"effective_value": f"value-of:{path.rsplit('/', 1)[-1]}"} if method == "GET" else {}


class FakeApps:
    """An App whose compute starts in the given state, recording each lifecycle call."""

    def __init__(self, state: ComputeState, pending: str | None = None) -> None:
        self.state, self.pending, self.calls = state, pending, []

    def get(self, name: str) -> SimpleNamespace:
        """Return the App as the SDK does: its compute state and any pending deployment."""
        pending = SimpleNamespace(deployment_id=self.pending) if self.pending else None
        return SimpleNamespace(name=name, compute_status=SimpleNamespace(state=self.state), pending_deployment=pending)

    def start_and_wait(self, name: str) -> None:
        """Start the compute."""
        self.calls.append("start")
        self.state = ComputeState.ACTIVE

    def wait_get_deployment_app_succeeded(self, app_name: str, deployment_id: str) -> None:
        """Wait for the resumed deployment."""
        self.calls.append(f"wait:{deployment_id}")
        self.pending = None

    def deploy_and_wait(self, app_name: str, app_deployment: object) -> None:
        """Deploy, recording what was deployed."""
        self.calls.append(("deploy", app_deployment))

    def stop_and_wait(self, name: str) -> None:
        """Stop the compute."""
        self.calls.append("stop")
        self.state = ComputeState.STOPPED


def test_runtime_credentials_are_read_from_the_environments_uc_secrets() -> None:
    """The runtime SPN's id and secret come from <catalog>.<schema>, as the course provisioned them."""
    api = FakeApi()

    credentials = runtime_credentials(SimpleNamespace(api_client=api), CONFIG)

    assert credentials == {
        "DATABRICKS_CLIENT_ID": "value-of:llmops_dev.nicholasmisawo.databricks_client_id",
        "DATABRICKS_CLIENT_SECRET": "value-of:llmops_dev.nicholasmisawo.databricks_client_secret",
    }
    assert all(query == {"include_value": "true"} for _, _, query in api.calls)


def test_read_uc_secret_falls_back_to_the_value_field() -> None:
    """Some responses carry the value as `value` rather than `effective_value`."""
    api = SimpleNamespace(do=lambda method, path, query: {"value": "secret"})

    assert read_uc_secret(SimpleNamespace(api_client=api), "c.s.k") == "secret"


def test_app_secret_grants_are_parent_use_and_read_on_the_two_secrets_only() -> None:
    """The App SPN can read the runtime SPN's credentials and nothing else in the schema."""
    assert app_secret_grants(CONFIG) == [
        ("catalog", "llmops_dev", "USE_CATALOG"),
        ("schema", "llmops_dev.nicholasmisawo", "USE_SCHEMA"),
        ("secret", "llmops_dev.nicholasmisawo.databricks_client_id", "READ_SECRET"),
        ("secret", "llmops_dev.nicholasmisawo.databricks_client_secret", "READ_SECRET"),
    ]


def test_grant_app_secret_access_adds_each_privilege_for_the_app_spn() -> None:
    """One PATCH per securable, adding only that privilege for the App's principal."""
    api = FakeApi()

    grant_app_secret_access(SimpleNamespace(api_client=api), CONFIG, "app-spn")

    patches = [body for method, _, body in api.calls if method == "PATCH"]
    assert len(patches) == 4
    assert patches[2] == {"changes": [{"principal": "app-spn", "add": ["READ_SECRET"]}]}


def test_deploy_app_starts_a_stopped_app_and_waits_for_its_resumed_deployment_first() -> None:
    """A stopped App is started, its resumed deployment awaited, then the new source deployed."""
    apps = FakeApps(ComputeState.STOPPED, pending="resumed-1")

    deploy_app(SimpleNamespace(apps=apps), APP, "/Workspace/files", {"FCR_ENV": "dev"})

    assert apps.calls[:2] == ["start", "wait:resumed-1"]
    [(_, deployment)] = [call for call in apps.calls if isinstance(call, tuple)]
    assert (deployment.source_code_path, deployment.command) == ("/Workspace/files", APP_COMMAND)
    assert [(var.name, var.value) for var in deployment.env_vars] == [("FCR_ENV", "dev")]


def test_deploy_app_deploys_a_running_app_straight_away() -> None:
    """A running App with nothing pending is deployed without starting or waiting."""
    apps = FakeApps(ComputeState.ACTIVE)

    deploy_app(SimpleNamespace(apps=apps), APP, "/Workspace/files", {})

    assert [call[0] if isinstance(call, tuple) else call for call in apps.calls] == ["deploy"]


@pytest.mark.parametrize(("state", "calls"), [(ComputeState.ACTIVE, ["stop"]), (ComputeState.STOPPED, [])])
def test_stop_app_stops_only_running_compute(state: ComputeState, calls: list[str]) -> None:
    """Stopping a stopped App does nothing, so it's safe in a finally block."""
    apps = FakeApps(state)

    stop_app(SimpleNamespace(apps=apps), APP)

    assert apps.calls == calls


def test_response_answer_reads_only_the_message_text() -> None:
    """Tool calls and their results come before the answer and aren't part of it."""
    body = {
        "output": [
            {"type": "function_call", "name": "search_fcr"},
            {"type": "function_call_output", "output": "[...]"},
            {"type": "message", "content": [{"type": "output_text", "text": "Eligible capital was 1,757.3."}]},
        ]
    }

    assert response_answer(body) == "Eligible capital was 1,757.3."


def serving(*statuses: int) -> tuple[object, list[int]]:
    """Patch requests.get to answer each status in turn, recording the polls."""
    answers, polls = list(statuses), []

    def get(url: str, headers: dict, timeout: int) -> SimpleNamespace:
        polls.append(answers[0])
        return SimpleNamespace(status_code=answers.pop(0) if len(answers) > 1 else answers[0])

    return patch("fcr_curator.app_release.requests.get", get), polls


STARTING_APP = SimpleNamespace(name=APP, url="https://fcr-nicholasmisawo-dev.example")


def test_wait_until_serving_waits_out_the_starting_502s() -> None:
    """The gap between "deployment done" and the server listening is waited out, not reported as a failure."""
    patched, polls = serving(502, 503, 200)

    with patched:
        wait_until_serving(STARTING_APP, "token", sleep=lambda seconds: None)

    assert polls == [502, 503, 200]


def test_wait_until_serving_raises_at_once_on_an_answer_waiting_wont_fix() -> None:
    """A 401 means the caller can't use the App; polling longer wouldn't help."""
    patched, _ = serving(401)

    with patched, pytest.raises(RuntimeError, match="HTTP 401"):
        wait_until_serving(STARTING_APP, "token", sleep=lambda seconds: None)


def test_wait_until_serving_gives_up_after_its_wait() -> None:
    """An App that never starts serving fails the release instead of hanging it."""
    patched, _ = serving(502)

    with patched, pytest.raises(TimeoutError, match="HTTP 502"):
        wait_until_serving(STARTING_APP, "token", wait_seconds=0, sleep=lambda seconds: None)


def test_grant_app_secret_access_skips_privileges_already_held() -> None:
    """A privilege granted ahead of the release isn't granted again, so the release needn't hold MANAGE."""
    calls = []

    def do(method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        calls.append(method)
        held = ["USE_CATALOG", "USE_SCHEMA", "READ_SECRET"]
        return {"privilege_assignments": [{"principal": "app-spn", "privileges": held}]} if method == "GET" else {}

    grant_app_secret_access(SimpleNamespace(api_client=SimpleNamespace(do=do)), CONFIG, "app-spn")

    assert "PATCH" not in calls
