"""Promote dev's finished FCR data into acc or prd, so the App there has something to answer from.

The data pipeline (search, download, parse, chunk, embed) runs in dev only: running it again per environment
would repeat hours of compute and the SerpAPI search budget. Instead the target's own service principal,
which alone may write the acc or prd schema, deep-clones dev's three finished tables:

| Table | Used by |
|---|---|
| fcr_knowledge_base | search_fcr and extract_fcr_content, once synced to Lakebase |
| fcr_register | the get_fcr_details UC function and the Genie space |
| dim_fcr_entities | the same |

A deep clone copies the data and the table's properties; rerunning it brings the copy up to date. Change Data
Feed is switched on explicitly, since the Lakebase sync reads the copy through it.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState
from loguru import logger

from fcr_curator.tables import KNOWLEDGE_BASE_TABLE, REGISTER_TABLE
from fcr_curator.uc_functions import ENTITIES_TABLE

PROMOTED_TABLES = (KNOWLEDGE_BASE_TABLE, REGISTER_TABLE, ENTITIES_TABLE)
STATEMENT_WAIT = "50s"  # The longest the Statement Execution API waits inline; a clone polls on after it
STATEMENT_POLL_SECONDS = 10


@dataclass(frozen=True)
class Promotion:
    """Copy PROMOTED_TABLES from one schema to another, both as <catalog>.<schema>."""

    source_schema: str
    target_schema: str

    def __post_init__(self) -> None:
        """Refuse to copy a schema onto itself, which a dev run of the job would otherwise do."""
        if self.source_schema == self.target_schema:
            raise ValueError(f"Nothing to promote: source and target are both {self.source_schema}")

    def statements(self) -> list[str]:
        """Return the SQL that copies each table and turns on the Change Data Feed the Lakebase sync reads."""
        statements = []
        for table in PROMOTED_TABLES:
            target = f"{self.target_schema}.{table}"
            statements.append(f"CREATE OR REPLACE TABLE {target} DEEP CLONE {self.source_schema}.{table}")
            statements.append(f"ALTER TABLE {target} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
        return statements


def run_statements(
    workspace: WorkspaceClient,
    warehouse_id: str,
    statements: list[str],
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run each statement on the warehouse in order, raising RuntimeError with its error if one fails."""
    for statement in statements:
        logger.info(statement)
        response = workspace.statement_execution.execute_statement(
            warehouse_id=warehouse_id, statement=statement, wait_timeout=STATEMENT_WAIT
        )
        while response.status.state in (StatementState.PENDING, StatementState.RUNNING):
            sleep(STATEMENT_POLL_SECONDS)
            response = workspace.statement_execution.get_statement(response.statement_id)
        if response.status.state != StatementState.SUCCEEDED:
            error = response.status.error.message if response.status.error else response.status.state
            raise RuntimeError(f"{statement} failed: {error}")
