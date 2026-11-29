# Databricks notebook source
# MAGIC %md
# MAGIC # Index this environment's Lakebase knowledge base for search
# MAGIC
# MAGIC Creates the full-text index keyword and hybrid search use on the synced table
# MAGIC (`LakebasePgVectorManager.ensure_indexes`); does nothing if it exists. Run after the sync: recreating the
# MAGIC synced table drops its indexes.

# COMMAND ----------
# On Databricks, use psycopg's pure-Python build with the system's libpq: its binary build aborted Python
# on serverless compute (docs/08-agent.md). Set before anything imports psycopg.

import os

if "DATABRICKS_RUNTIME_VERSION" in os.environ:
    os.environ["PSYCOPG_IMPL"] = "python"

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from fcr_curator.config import get_widget, load_config
from fcr_curator.vector_search import LakebasePgVectorManager

ENV = get_widget("env", "dev")
cfg = load_config("../../project_config.yml", env=ENV)
LakebasePgVectorManager(cfg, ENV, WorkspaceClient()).ensure_indexes()
