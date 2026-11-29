# Databricks notebook source
# MAGIC %md
# MAGIC # 5.1 Deploy, call and stop the FCR agent App
# MAGIC
# MAGIC The course's notebook 5.1 for this project. `databricks bundle deploy` has created the App
# MAGIC (`resources/agent_app.yml`) and its service principal, and uploaded the source; this notebook does the rest:
# MAGIC
# MAGIC 1. **Grant permissions.** The App SPN gets `READ_SECRET` on the runtime SPN's two UC secrets (and parent
# MAGIC    `USE`), nothing more. The runtime SPN, which the agent runs as, gets `SELECT, MODIFY` on the trace tables.
# MAGIC 2. **Deploy** the uploaded source with the Apps SDK: start the App if stopped, then deploy and wait.
# MAGIC 3. **Call** the App's Responses API with an OAuth token for the App, and check the answer.
# MAGIC 4. **Find the call's trace** in the agent's experiment, written by the App.
# MAGIC 5. **Stop** the App, which costs money while it runs.
# MAGIC
# MAGIC To try the App's page in your browser before it stops, set the `keep_running` widget (job parameter) to
# MAGIC `true` and open the App from **Compute → Apps**. Stop it there afterwards (**Stop**), or with
# MAGIC `databricks apps stop fcr-nicholasmisawo-<env>`. A stopped App keeps its deployment and starts again later.

# COMMAND ----------
# On Databricks, use psycopg's pure-Python build (docs/08-agent.md): importing the agent's constants loads it

import os

if "DATABRICKS_RUNTIME_VERSION" in os.environ:
    os.environ["PSYCOPG_IMPL"] = "python"

# COMMAND ----------

from uuid import uuid4

from databricks.sdk import WorkspaceClient
from databricks.sdk.runtime import dbutils, display
from loguru import logger

from fcr_curator.agent import NO_ANSWER
from fcr_curator.app_release import (
    CLIENT_ID_SECRET,
    app_oauth_token,
    call_app,
    deploy_app,
    grant_app_secret_access,
    stop_app,
    wait_until_serving,
)
from fcr_curator.config import get_widget, load_config
from fcr_curator.mcp import DEV_GENIE_SPACE_ID
from fcr_curator.tracing import ensure_trace_access, session_traces, trace_grants, use_experiment

# COMMAND ----------
# Settings

ENV = get_widget("env", "dev")
GENIE_SPACE_ID = get_widget("genie_space_id", DEV_GENIE_SPACE_ID)
# The bundle's uploaded files: the job passes ${workspace.file_path}; interactively, this notebook's bundle root
SOURCE_CODE_PATH = get_widget("source_code_path", os.path.abspath("../.."))
GIT_SHA = get_widget("git_sha", "local")
KEEP_RUNNING = get_widget("keep_running", "false").lower() == "true"
QUESTION = "How did Wilton Re's solvency compare with its enhanced capital requirement in 2024?"
EXPECTED_FIGURES = ("1,757.3", "717.1")  # Wilton Re's 2024 eligible capital and ECR, from its FCR

cfg = load_config("project_config.yml", env=ENV)
workspace = WorkspaceClient()
experiment = use_experiment(cfg, cfg.experiment_name)
app = workspace.apps.get(name=cfg.agent_app_name)
logger.info(f"App {app.name}: {app.url}, compute {app.compute_status.state if app.compute_status else '?'}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. Grant permissions
# MAGIC
# MAGIC Two identities, as in the course:
# MAGIC
# MAGIC | Identity | Gets | Why |
# MAGIC |---|---|---|
# MAGIC | App SPN (generated with the App) | `USE CATALOG`, `USE SCHEMA`, `READ_SECRET` on the two secrets | To read the runtime SPN's credentials at startup |
# MAGIC | Runtime SPN (`sp-deploy-nicholasmisawo-<env>`) | `SELECT, MODIFY` on the trace tables, `SELECT` on the views | The agent runs as it, and writes its traces |
# MAGIC
# MAGIC The runtime SPN's other access (gateway models, Lakebase, the UC function, Genie, the warehouse) is
# MAGIC provisioned or granted by the bundle; `docs/11-app.md` lists each.

# COMMAND ----------

if not app.service_principal_client_id:
    raise RuntimeError(f"{app.name} has no service principal yet: run `databricks bundle deploy -t {ENV}` first")
grant_app_secret_access(workspace, cfg, app.service_principal_client_id)

runtime_spn = dbutils.secrets.get(catalog=cfg.catalog, schema=cfg.schema, key=CLIENT_ID_SECRET)
tables = workspace.tables.list(catalog_name=cfg.catalog, schema_name=cfg.schema)
ensure_trace_access(workspace, trace_grants(tables, cfg.tracing.table_prefix), runtime_spn)
logger.info("The runtime SPN can write the agent's traces")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Deploy, 3. call, 4. find the trace
# MAGIC
# MAGIC Unless `keep_running` is `true`, the App is stopped afterwards even if a step fails.

# COMMAND ----------

session_id = f"app-{uuid4()}"
try:
    app = deploy_app(
        workspace,
        cfg.agent_app_name,
        SOURCE_CODE_PATH,
        {"FCR_ENV": ENV, "GENIE_SPACE_ID": GENIE_SPACE_ID, "GIT_SHA": GIT_SHA},
    )
    logger.info(f"Deployed {app.active_deployment.deployment_id}: {app.app_status.state}")

    token = app_oauth_token(workspace, app)
    wait_until_serving(app, token)  # The deployment is reported done a few seconds before the server listens
    result = call_app(app, token, QUESTION, session_id, f"req-{uuid4()}")
    logger.info(f"HTTP {result.status_code}\n{result.answer}")
    if result.status_code != 200:
        raise RuntimeError(f"The App answered HTTP {result.status_code}: {result.answer}")
    if not result.answer.strip() or result.answer.strip() == NO_ANSWER:
        raise RuntimeError("The App returned no answer")
    missing = [figure for figure in EXPECTED_FIGURES if figure not in result.answer]
    if missing:
        logger.warning(f"The answer doesn't state {missing}: read it above before trusting this deployment")

    [trace] = session_traces(experiment.experiment_id, session_id)
    deployment = trace.info.tags.get("deployment_name")
    logger.info(
        f"Trace {trace.info.trace_id}: {trace.info.state}, deployment {deployment}, git_sha {trace.info.tags.get('git_sha')}"
    )
    if deployment != cfg.agent_app_name:
        raise RuntimeError(f"The trace names deployment {deployment!r}, not the App {cfg.agent_app_name!r}")
    names = {span.span_id: span.name for span in trace.data.spans}
    display(
        [
            {
                "span": span.name,
                "type": str(span.span_type),
                "parent": names.get(span.parent_id, ""),
                "seconds": round((span.end_time_ns - span.start_time_ns) / 1e9, 1),
                "status": span.status.status_code.value,
            }
            for span in trace.data.spans
        ]
    )
finally:
    if KEEP_RUNNING:
        logger.info(f"keep_running=true: {cfg.agent_app_name} is still running at {app.url}; stop it when done")
    else:
        stop_app(workspace, cfg.agent_app_name)
