# Databricks notebook source
# MAGIC %md
# MAGIC # Promote dev's FCR data into this environment
# MAGIC
# MAGIC Snapshots dev's finished tables (`fcr_knowledge_base`, `fcr_register`, `dim_fcr_entities`) into this
# MAGIC environment's schema (`promotion.py`), so the App in acc or prd has data to answer from. The rest of the
# MAGIC `fcr_promote_data` job then syncs the knowledge base to Lakebase, indexes it for search, registers the UC
# MAGIC function and creates the session table.
# MAGIC
# MAGIC Runs as the environment's own service principal, which alone may write its schema; that service principal
# MAGIC needs `USE SCHEMA` on dev's schema, `SELECT` on its three tables, and `READ VOLUME` on its PDF volume (the
# MAGIC register and entity list are views that list it). Uses no SerpAPI searches and no embedding calls.

# COMMAND ----------

from databricks.sdk import WorkspaceClient
from loguru import logger

from fcr_curator.config import get_widget, load_config
from fcr_curator.promotion import Promotion, run_statements

# COMMAND ----------
# Settings

ENV = get_widget("env", "acc")
SOURCE_ENV = get_widget("source_env", "dev")
cfg = load_config("../../project_config.yml", env=ENV)
source = load_config("../../project_config.yml", env=SOURCE_ENV)
promotion = Promotion(source_schema=source.full_schema_name, target_schema=cfg.full_schema_name)
workspace = WorkspaceClient()
logger.info(
    f"Promoting {promotion.source_schema} to {promotion.target_schema} as {workspace.current_user.me().user_name}"
)

# COMMAND ----------
# Copy the tables

run_statements(workspace, cfg.warehouse_id, promotion.statements())
logger.info(f"Promoted {promotion.source_schema} to {promotion.target_schema}")
