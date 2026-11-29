"""Tests for keeping a Lakebase synced table of the searchable chunks."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from databricks.sdk.errors import NotFound
from databricks.sdk.service.pipelines import UpdateInfoState
from databricks.sdk.service.postgres import (
    SyncedTableState,
    SyncedTableSyncedTableSpecPgSpecificType,
    SyncedTableSyncedTableSpecSyncedTableSchedulingPolicy,
)

from fcr_curator.config import ProjectConfig
from fcr_curator.lakebase import (
    connection_settings,
    endpoint_path,
    sync_to_lakebase,
    synced_table_name,
    synced_table_spec,
)

CONFIG = ProjectConfig.from_yaml(str(Path(__file__).resolve().parents[1] / "project_config.yml"), "dev")
SOURCE = "llmops_dev.nicholasmisawo.fcr_knowledge_base"


class FakeWorkspace:
    """Records synced-table and pipeline calls.

    The synced table exists only if given a pipeline id; creating one ends in created_state, and a
    refresh ends in refresh_state.
    """

    def __init__(
        self,
        existing_pipeline_id: str | None = None,
        created_state: SyncedTableState = SyncedTableState.SYNCED_TABLE_ONLINE,
        refresh_state: UpdateInfoState = UpdateInfoState.COMPLETED,
        running_update: str | None = None,
    ) -> None:
        self.created: list[str] = []
        self.refreshed: list[str] = []
        self.full_refreshes: list[bool] = []
        self.awaited: list[str] = []

        def get_synced_table(name: str) -> SimpleNamespace:
            if existing_pipeline_id is None:
                raise NotFound(f"{name} not found")
            return SimpleNamespace(status=SimpleNamespace(pipeline_id=existing_pipeline_id, detailed_state="ONLINE"))

        def create_synced_table(synced_table: object, synced_table_id: str) -> SimpleNamespace:
            self.created.append(synced_table_id)
            status = SimpleNamespace(detailed_state=created_state, message="extension missing")
            return SimpleNamespace(wait=lambda: SimpleNamespace(status=status))

        def start_update(pipeline_id: str, full_refresh: bool = False) -> SimpleNamespace:
            self.refreshed.append(pipeline_id)
            self.full_refreshes.append(full_refresh)
            return SimpleNamespace(update_id="update-1")

        def get_update(pipeline_id: str, update_id: str) -> SimpleNamespace:
            self.awaited.append(update_id)
            state = UpdateInfoState.FAILED if update_id == running_update else refresh_state
            return SimpleNamespace(update=SimpleNamespace(state=state))

        def get(pipeline_id: str) -> SimpleNamespace:
            states = [SimpleNamespace(update_id="old", state=UpdateInfoState.COMPLETED)]
            if running_update:
                states.insert(0, SimpleNamespace(update_id=running_update, state=UpdateInfoState.RUNNING))
            return SimpleNamespace(latest_updates=states)

        self.postgres = SimpleNamespace(get_synced_table=get_synced_table, create_synced_table=create_synced_table)
        self.pipelines = SimpleNamespace(start_update=start_update, get_update=get_update, get=get)


def test_synced_table_name_keeps_environments_apart() -> None:
    """The name says it's the Lakebase copy, and names the environment, since all share one database."""
    assert synced_table_name(CONFIG, "dev") == "llmops_dev.nicholasmisawo.fcr_knowledge_base_lakebase_dev"


def test_synced_table_spec_keys_by_source_key_and_stores_embeddings_as_vectors() -> None:
    """Knowledge base rows are keyed by source_key, and the embedding arrives as a pgvector vector(1024)."""
    spec = synced_table_spec(CONFIG, SOURCE)

    assert spec.source_table_full_name == SOURCE
    assert spec.primary_key_columns == ["source_key"]
    [override] = spec.type_overrides
    assert (override.column_name, override.size) == ("embedding", 1024)
    assert override.pg_type == SyncedTableSyncedTableSpecPgSpecificType.PG_SPECIFIC_TYPE_VECTOR


def test_synced_table_spec_refreshes_on_request_on_the_project_branch_under_the_usage_policy() -> None:
    """The sync is TRIGGERED, targets the provisioned project's production branch, and is billed to the usage policy."""
    spec = synced_table_spec(CONFIG, SOURCE)

    assert spec.scheduling_policy == SyncedTableSyncedTableSpecSyncedTableSchedulingPolicy.TRIGGERED
    assert spec.branch == "projects/lb-llmops-nicholasmisawo/branches/production"
    assert spec.postgres_database == "databricks_postgres"
    assert spec.new_pipeline_spec.budget_policy_id == CONFIG.usage_policy_id


def test_sync_to_lakebase_creates_a_missing_synced_table() -> None:
    """The first run creates the synced table, which copies every row."""
    workspace = FakeWorkspace()

    assert (
        sync_to_lakebase(workspace, "c.s.fcr_knowledge_base_lakebase_dev", synced_table_spec(CONFIG, SOURCE))
        == "created"
    )
    assert workspace.created == ["c.s.fcr_knowledge_base_lakebase_dev"]
    assert workspace.refreshed == []


def test_sync_to_lakebase_refreshes_an_existing_synced_table() -> None:
    """Later runs refresh the existing sync pipeline and wait for it, instead of creating another."""
    workspace = FakeWorkspace(existing_pipeline_id="pipeline-1")

    assert (
        sync_to_lakebase(workspace, "c.s.fcr_knowledge_base_lakebase_dev", synced_table_spec(CONFIG, SOURCE))
        == "refreshed"
    )
    assert workspace.refreshed == ["pipeline-1"]
    assert workspace.created == []


def test_sync_to_lakebase_fails_when_creating_the_synced_table_fails() -> None:
    """A synced table that ends up OFFLINE_FAILED fails the run instead of reporting success."""
    workspace = FakeWorkspace(created_state=SyncedTableState.SYNCED_TABLE_OFFLINE_FAILED)

    with pytest.raises(RuntimeError, match="extension missing"):
        sync_to_lakebase(workspace, "c.s.fcr_knowledge_base_lakebase_dev", synced_table_spec(CONFIG, SOURCE))


def test_sync_to_lakebase_fails_when_a_refresh_fails() -> None:
    """A refresh whose pipeline update fails fails the run."""
    workspace = FakeWorkspace(existing_pipeline_id="pipeline-1", refresh_state=UpdateInfoState.FAILED)

    with pytest.raises(RuntimeError, match="FAILED"):
        sync_to_lakebase(workspace, "c.s.fcr_knowledge_base_lakebase_dev", synced_table_spec(CONFIG, SOURCE))


def test_sync_to_lakebase_full_refresh_copies_every_row_again() -> None:
    """After the source was replaced, as promotion does, the refresh is a full one."""
    workspace = FakeWorkspace(existing_pipeline_id="pipeline-1")

    outcome = sync_to_lakebase(
        workspace, "c.s.fcr_knowledge_base_lakebase_acc", synced_table_spec(CONFIG, SOURCE), full_refresh=True
    )

    assert (outcome, workspace.full_refreshes) == ("fully refreshed", [True])


def test_sync_to_lakebase_waits_for_an_update_already_running_before_starting_its_own() -> None:
    """A retry still running would make a new update fail to start; it's waited for, whatever its outcome."""
    workspace = FakeWorkspace(existing_pipeline_id="pipeline-1", running_update="retry-1")

    sync_to_lakebase(workspace, "c.s.fcr_knowledge_base_lakebase_acc", synced_table_spec(CONFIG, SOURCE))

    assert workspace.awaited == ["retry-1", "update-1"]
    assert workspace.refreshed == ["pipeline-1"]


def test_endpoint_path_points_at_the_projects_primary_compute() -> None:
    """Connections go to the read-write compute on the production branch."""
    assert endpoint_path(CONFIG) == "projects/lb-llmops-nicholasmisawo/branches/production/endpoints/primary"


def postgres_workspace(credentials: list[str]) -> SimpleNamespace:
    """Build a workspace whose endpoints all have one host, recording which endpoint each credential was for."""

    def generate_database_credential(endpoint: str) -> SimpleNamespace:
        credentials.append(endpoint)
        return SimpleNamespace(token="token")

    def get_endpoint(name: str) -> SimpleNamespace:
        return SimpleNamespace(status=SimpleNamespace(hosts=SimpleNamespace(host="looked-up-host")))

    return SimpleNamespace(
        postgres=SimpleNamespace(get_endpoint=get_endpoint, generate_database_credential=generate_database_credential),
        current_user=SimpleNamespace(me=lambda: SimpleNamespace(user_name="me@example.com")),
    )


@pytest.fixture
def no_connection_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Clear the connection variables, returning monkeypatch so a test can set the ones it's about."""
    for name in ("LAKEBASE_ENDPOINT", "PGHOST", "PGDATABASE", "DATABRICKS_CLIENT_ID"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_connection_settings_default_to_the_projects_primary_compute_and_the_current_user(
    no_connection_env: pytest.MonkeyPatch,
) -> None:
    """With nothing in the environment, a laptop connects to the configured project as its own user."""
    credentials: list[str] = []

    settings = connection_settings(postgres_workspace(credentials), CONFIG)

    assert settings == {
        "host": "looked-up-host",
        "dbname": "databricks_postgres",
        "user": "me@example.com",
        "password": "token",
    }
    assert credentials == [endpoint_path(CONFIG)]


def test_connection_settings_follow_the_environment_when_it_names_an_endpoint(
    no_connection_env: pytest.MonkeyPatch,
) -> None:
    """An app's endpoint, host, database and service principal all replace the defaults."""
    no_connection_env.setenv("LAKEBASE_ENDPOINT", "projects/app/branches/b/endpoints/e")
    no_connection_env.setenv("PGHOST", "app-host")
    no_connection_env.setenv("PGDATABASE", "app_db")
    no_connection_env.setenv("DATABRICKS_CLIENT_ID", "client-id")
    credentials: list[str] = []

    settings = connection_settings(postgres_workspace(credentials), CONFIG)

    assert settings == {"host": "app-host", "dbname": "app_db", "user": "client-id", "password": "token"}
    assert credentials == ["projects/app/branches/b/endpoints/e"]


def test_connection_settings_ignore_a_host_without_an_endpoint(no_connection_env: pytest.MonkeyPatch) -> None:
    """A stray PGHOST mustn't pair another compute's host with this project's credential."""
    no_connection_env.setenv("PGHOST", "stray-host")
    no_connection_env.setenv("PGDATABASE", "stray_db")

    settings = connection_settings(postgres_workspace([]), CONFIG)

    assert (settings["host"], settings["dbname"]) == ("looked-up-host", "databricks_postgres")
