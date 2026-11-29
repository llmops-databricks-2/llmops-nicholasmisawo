"""Release the FCR agent as a Databricks App (lecture 5): grant, deploy, call, verify, stop.

The App runs two identities, as the course's does:

| Identity | Who | Does |
|---|---|---|
| App service principal | Created with the App by the bundle | Reads the runtime SPN's two UC secrets at startup, nothing else |
| Runtime service principal | The deploy SPN (sp-deploy-nicholasmisawo-<env>) | Everything the agent does: gateway, Lakebase, Genie, UC function, traces |

The course calls reusing the deploy SPN at runtime a shortcut, not a production pattern: one identity both
deploys and runs. The secret grants are the only access the generated App SPN gets.

Deploying follows the App lifecycle: a stopped App is started, any resumed deployment is waited for, then the
bundle's uploaded source is deployed. The caller then exchanges its Databricks token for an OAuth token scoped
to the App (Apps don't accept a personal access token), and calls the App's Responses API.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

import requests
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.apps import App, AppDeployment, ComputeState, EnvVar
from loguru import logger

from fcr_curator.config import ProjectConfig

# The runtime SPN's credentials, provisioned by the course in <catalog>.<schema>
CLIENT_ID_SECRET = "databricks_client_id"
CLIENT_SECRET_SECRET = "databricks_client_secret"
APP_COMMAND = ["uv", "run", "--no-dev", "start-server"]  # --no-dev: the App doesn't need databricks-connect
TOKEN_EXCHANGE_TIMEOUT_SECONDS = 30
# A deployment is reported done a few seconds before the server listens; until then the App answers 502 or 503
SERVING_WAIT_SECONDS = 180
SERVING_POLL_SECONDS = 5
NOT_YET_SERVING = {502, 503, 504}


def read_uc_secret(workspace: WorkspaceClient, full_name: str) -> str:
    """Return a UC secret's value. The SDK we pin can't ask for the value, so this calls the REST API."""
    path = f"/api/2.1/unity-catalog/secrets/{quote(full_name, safe='')}"
    response = workspace.api_client.do("GET", path, query={"include_value": "true"})
    return response.get("effective_value") or response["value"]


def runtime_credentials(workspace: WorkspaceClient, config: ProjectConfig) -> dict[str, str]:
    """Return the runtime SPN's client id and secret, read as whoever workspace authenticates as."""
    schema = config.full_schema_name
    return {
        "DATABRICKS_CLIENT_ID": read_uc_secret(workspace, f"{schema}.{CLIENT_ID_SECRET}"),
        "DATABRICKS_CLIENT_SECRET": read_uc_secret(workspace, f"{schema}.{CLIENT_SECRET_SECRET}"),
    }


def app_secret_grants(config: ProjectConfig) -> list[tuple[str, str, str]]:
    """Return what the App SPN needs to read the runtime SPN's secrets: (securable type, name, privilege)."""
    schema = config.full_schema_name
    return [
        ("catalog", config.catalog, "USE_CATALOG"),
        ("schema", schema, "USE_SCHEMA"),
        ("secret", f"{schema}.{CLIENT_ID_SECRET}", "READ_SECRET"),
        ("secret", f"{schema}.{CLIENT_SECRET_SECRET}", "READ_SECRET"),
    ]


def held_privileges(workspace: WorkspaceClient, securable_type: str, full_name: str, principal: str) -> set[str]:
    """Return the privileges principal holds directly on a securable, read through the REST API."""
    response = workspace.api_client.do(
        "GET", f"/api/2.1/unity-catalog/permissions/{securable_type}/{quote(full_name, safe='')}"
    )
    return {
        privilege
        for assignment in response.get("privilege_assignments", [])
        if assignment.get("principal") == principal
        for privilege in assignment.get("privileges", [])
    }


def grant_app_secret_access(workspace: WorkspaceClient, config: ProjectConfig, principal: str) -> None:
    """Grant the App SPN parent use and READ_SECRET on the two secrets, and nothing more.

    Each privilege is granted only if missing, so one granted ahead of a release (by someone with MANAGE)
    doesn't need the release's identity to hold MANAGE. READ_SECRET isn't in the SDK's Privilege enum yet, so
    the grants go through the REST API, as the course does.
    """
    for securable_type, full_name, privilege in app_secret_grants(config):
        if privilege in held_privileges(workspace, securable_type, full_name, principal):
            logger.info(f"The App SPN already has {privilege} on {full_name}")
            continue
        workspace.api_client.do(
            "PATCH",
            f"/api/2.1/unity-catalog/permissions/{securable_type}/{quote(full_name, safe='')}",
            body={"changes": [{"principal": principal, "add": [privilege]}]},
        )
        logger.info(f"Granted {privilege} on {full_name} to the App SPN")


def deploy_app(workspace: WorkspaceClient, app_name: str, source_code_path: str, env_vars: dict[str, str]) -> App:
    """Start the App if stopped, wait out any resumed deployment, then deploy the source and wait for it."""
    app = workspace.apps.get(name=app_name)
    if app.compute_status and app.compute_status.state == ComputeState.STOPPED:
        logger.info(f"Starting {app_name}")
        workspace.apps.start_and_wait(name=app_name)
        app = workspace.apps.get(name=app_name)
    if app.pending_deployment:  # Starting resumes the last deployment; a new one must wait for it
        workspace.apps.wait_get_deployment_app_succeeded(
            app_name=app_name, deployment_id=app.pending_deployment.deployment_id
        )
    logger.info(f"Deploying {source_code_path} to {app_name}")
    workspace.apps.deploy_and_wait(
        app_name=app_name,
        app_deployment=AppDeployment(
            source_code_path=source_code_path,
            command=APP_COMMAND,
            env_vars=[EnvVar(name=name, value=value) for name, value in env_vars.items()],
        ),
    )
    return workspace.apps.get(name=app_name)


def stop_app(workspace: WorkspaceClient, app_name: str) -> None:
    """Stop the App's compute, which costs money while it runs; a no-op if it's already stopped."""
    app = workspace.apps.get(name=app_name)
    if app.compute_status and app.compute_status.state != ComputeState.STOPPED:
        workspace.apps.stop_and_wait(name=app_name)
        logger.info(f"Stopped {app_name}")


def app_oauth_token(workspace: WorkspaceClient, app: App) -> str:
    """Return an OAuth token for calling app, exchanged from the caller's own Databricks token.

    On a Databricks cluster the caller's token is the runtime's; a new personal access token is rejected by
    this exchange. Never log the token.
    """
    caller_token = workspace.config.authenticate()["Authorization"].removeprefix("Bearer ")
    response = requests.post(
        f"{workspace.config.host.rstrip('/')}/oidc/v1/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": caller_token,
            "subject_token_type": "urn:databricks:params:oauth:token-type:personal-access-token",
            "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "scope": "all-apis",
            "audience": app.oauth2_app_client_id,
        },
        timeout=TOKEN_EXCHANGE_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def wait_until_serving(
    app: App,
    token: str,
    wait_seconds: float = SERVING_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Return once the App's page answers, polling while it's still starting; TimeoutError if it never does.

    Databricks reports a deployment done a few seconds before the App's server listens, and a call in that gap
    gets a 502. Any other failure (a 401, a 404) isn't a matter of waiting, so it's raised at once.
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        status = requests.get(app.url, headers={"Authorization": f"Bearer {token}"}, timeout=30).status_code
        if status == 200:
            return
        if status not in NOT_YET_SERVING:
            raise RuntimeError(f"{app.name} answered HTTP {status} while starting")
        if time.monotonic() > deadline:
            raise TimeoutError(f"{app.name} still answered HTTP {status} after {wait_seconds}s")
        logger.info(f"{app.name} isn't serving yet (HTTP {status}); waiting")
        sleep(SERVING_POLL_SECONDS)


@dataclass(frozen=True)
class AppCall:
    """One call to the App: its HTTP status, the answer's text, and the request it was sent as."""

    status_code: int
    answer: str
    session_id: str
    request_id: str


def response_answer(body: dict) -> str:
    """Return the answer's text from a Responses API body, without the tool calls before it."""
    return "\n".join(
        part["text"]
        for item in body.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )


def call_app(app: App, token: str, question: str, session_id: str, request_id: str) -> AppCall:
    """Ask the App one question through its Responses API, in session_id, and return what came back."""
    response = requests.post(
        f"{app.url.rstrip('/')}/responses",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "input": [{"role": "user", "content": question}],
            "custom_inputs": {"session_id": session_id, "request_id": request_id},
        },
        timeout=300,  # A turn can take a few tool rounds; the slowest seen took under two minutes
    )
    answer = response_answer(response.json()) if response.ok else response.text[:500]
    return AppCall(response.status_code, answer, session_id, request_id)
