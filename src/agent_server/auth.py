"""Run the App's agent as the runtime service principal, set before MLflow or any SDK client is created.

A Databricks App starts with its own generated service principal's credentials in DATABRICKS_CLIENT_ID and
DATABRICKS_CLIENT_SECRET. That SPN may only read the runtime SPN's two UC secrets (app_release.py grants
it), so the App reads them and replaces its credentials with the runtime SPN's: every client created after
this authenticates as the runtime SPN. This is the course's pattern; see app_release.py for why it's a shortcut.
"""

import os

from databricks.sdk import WorkspaceClient

from fcr_curator.app_release import runtime_credentials
from fcr_curator.config import ProjectConfig


def use_runtime_identity(config: ProjectConfig) -> None:
    """Replace the App SPN's credentials in this process's environment with the runtime SPN's."""
    app_identity = WorkspaceClient()
    os.environ.update(runtime_credentials(app_identity, config))
    os.environ["DATABRICKS_HOST"] = app_identity.config.host
