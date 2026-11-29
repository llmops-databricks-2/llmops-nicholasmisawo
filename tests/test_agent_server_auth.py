"""Tests for the App's startup identity swap: the agent must run as the runtime SPN, not the App's own SPN."""

import os
from types import SimpleNamespace

import pytest

from agent_server import auth
from fcr_curator.config import ProjectConfig

CONFIG = ProjectConfig.from_yaml("project_config.yml", "dev")


def test_use_runtime_identity_replaces_the_app_spns_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clients created afterwards authenticate as the runtime SPN, on the App's own workspace."""
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "app-spn")
    monkeypatch.setenv("DATABRICKS_CLIENT_SECRET", "app-spn-secret")
    app_identity = SimpleNamespace(config=SimpleNamespace(host="https://workspace.example"))
    monkeypatch.setattr(auth, "WorkspaceClient", lambda: app_identity)
    monkeypatch.setattr(
        auth,
        "runtime_credentials",
        lambda workspace, config: {"DATABRICKS_CLIENT_ID": "runtime-spn", "DATABRICKS_CLIENT_SECRET": "runtime-secret"},
    )

    auth.use_runtime_identity(CONFIG)

    assert (os.environ["DATABRICKS_CLIENT_ID"], os.environ["DATABRICKS_CLIENT_SECRET"]) == (
        "runtime-spn",
        "runtime-secret",
    )
    assert os.environ["DATABRICKS_HOST"] == "https://workspace.example"
