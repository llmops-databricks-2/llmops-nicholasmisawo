# Bermuda Financial Condition Report Curator

**Databricks LLMOps | Bermuda Insurer and Reinsurer Financial Condition Reports Assistant**

An assistant for the Financial Condition Reports (FCRs) Bermuda commercial insurers and reinsurers
publish. It finds each company's report, and answers questions grounded in the figures the reports
disclose, with citations.
Built for the **LLMOps with Databricks** course.

## The problem

Under the Bermuda Monetary Authority's disclosure rules, commercial insurers and reinsurers publish an
annual FCR on business, governance, risk profile, solvency and capital. Each company posts its own PDF on
its own website in its own layout, so comparing companies or years means hunting down and reading dozens of long
reports. The assistant is for analysts, reinsurance buyers, and risk and compliance teams who follow the
market. It should answer questions like:

- How did Example Re's solvency ratio compare with its capital requirement in 2024?
- Which insurers and reinsurers reported the largest change in available statutory capital last year?
- How do Class 4 (re)insurers describe their exposure to catastrophe risk?

## How it works

```text
   dbt                     Python                         dbt          Python           dbt
entity list   -> plan -> search + disclosures pages -> curate -> download PDFs -> parse -> chunk -> embed -> knowledge base
  (BMA)   fcr_search_plan  raw_fcr_search_hits            fcr_register  (volume)      fcr_parsed_documents        fcr_knowledge_base
                                                                                                                |
                                                                                              Lakebase (pgvector) copy
                                                                                                                |
              question -> rewrite -> semantic + keyword search (filtered) -> rerank -> cited, token-budgeted context
```

Python does only what dbt can't: calling SerpAPI, reading disclosures pages and downloading PDFs. It
appends what it saw to tables dbt defines, never updating a row; dbt plans the searches and works out
everything else.

One weekly job runs everything up to Lakebase; search runs on demand. The entity list is the BMA's
licensed Class 4, Long Term E, Class 3B and group insurers: every FCR kept is named after one of them,
and every citation opens the PDF at the cited page. The design, and what we found at each stage, are in
[`docs/`](docs/README.md):

| Doc | Covers |
|---|---|
| [01 Environment](docs/01-environment.md) | Resources, model services, environments, CI |
| [02 Layers and dbt](docs/02-layers-and-dbt.md) | The layers, the dbt models and where the dbt context engineering package is used |
| [03 Data pipeline](docs/03-data-pipeline.md) | Finding FCRs on a search (Google SerpAPI) budget, curation, tables |
| [04 Chunking](docs/04-chunking.md) | Two chunking strategies compared, boundaries, the embedding window |
| [05 Lakebase](docs/05-lakebase.md) | Embeddings and the synced pgvector copy of the knowledge base |
| [06 Search](docs/06-search.md) | Filtered, keyword and hybrid search, reranking, rewriting, token budget |
| [07 Context engineering](docs/07-context-engineering.md) | Every strategy that shapes what the model sees |
| [08 Agent](docs/08-agent.md) | The agent's tools, orchestration and session memory in Lakebase |
| [09 Tracing](docs/09-tracing.md) | Traces in Unity Catalog, who can write them, and the traced agent |
| [10 Evaluation](docs/10-evaluation.md) | Evaluation cases, scorers and results |
| [11 The agent as a Databricks App](docs/11-app.md) | The App, its permissions, the chat page, and the acc → prd release |

## Quick start

```bash
uv sync --extra dev --extra ci          # dependencies, including pytest and pre-commit
uvx pre-commit install                  # ruff and hygiene checks on every commit
uv run pytest                           # unit tests
```

Once per workspace, store the SerpAPI key as a secret:

```bash
databricks secrets create-scope fcr_curator --profile <profile>
databricks secrets put-secret fcr_curator serpapi_api_key --profile <profile>
```

Deploy and run:

```bash
databricks bundle validate -t dev
databricks bundle deploy -t dev
databricks bundle run fcr_pipeline -t dev --only dbt_search_plan,search_fcrs --params dry_run=true   # plan and cost, no searches
databricks bundle run fcr_pipeline -t dev                                                     # the whole pipeline
databricks bundle run fcr_pipeline -t dev --only dbt_register+                                # everything after search
```

The job runs dbt itself. To run dbt from your machine, see [02 Layers and dbt](docs/02-layers-and-dbt.md#running-dbt).

Search the knowledge base from your machine:

```bash
env -u DATABRICKS_WORKSPACE_ID DATABRICKS_CONFIG_PROFILE=<profile> uv run python notebooks/02_retrieval/search_knowledge_base.py
```

Set up the agent's tools and session table (the `fcr_agent` job), then talk to it from your machine. How
one turn works is drawn in [08 Agent](docs/08-agent.md#orchestration):

```bash
databricks bundle run fcr_agent -t dev
env -u DATABRICKS_WORKSPACE_ID DATABRICKS_CONFIG_PROFILE=<profile> uv run python notebooks/03_agent/fcr_agent.py
```

Trace it: set up trace storage and grants, then run the tracing examples and the traced agent (the
`fcr_tracing` job, described in [09 Tracing](docs/09-tracing.md)):

```bash
databricks bundle run fcr_tracing -t dev                                  # 4.0 to 4.4: traces, evaluation, registration
databricks bundle run fcr_tracing -t dev --only log_register --params register=false   # evaluate only
```

Serve it as a Databricks App: deploy, call and stop it in dev, or keep it running to use its chat page
([11 The agent as a Databricks App](docs/11-app.md)). acc and prd are released by the `cd` workflow
(**Actions → cd → Run workflow** from `main`), through GitHub OIDC, prd after approval:

```bash
databricks bundle run fcr_app -t dev                                   # deploy, call, check the trace, stop
databricks bundle run fcr_app -t dev --params keep_running=true        # leave it up; stop it from Compute > Apps
```

## Project layout

```text
src/fcr_curator/     the package: search planning, sources, curation, downloads, chunking, gateway, Lakebase, search, agent
src/agent_server/    the Databricks App: AgentServer at /responses, the chat page, feedback to MLflow
notebooks/
  01_ingestion/      search_fcrs (SerpAPI and pages), download_fcrs
  02_retrieval/      sync to Lakebase, search walkthrough, UI search queries (search_examples.sql)
  03_agent/          the agent's setup checks (UC function, Genie, tools, memory) and the agent itself
  04_tracing/        UC trace setup and grants, the tracing APIs, the traced agent, evaluation and registration
  05_app/            deploy, call and stop the App; promote dev's data to acc and prd
dbt/                 dbt project (own environment): BMA seeds, search plan, curation, parsing, chunking, embeddings
resources/           the bundle's jobs (01 to 06, in the order they run), the App and the Genie space
.github/workflows/   CI (pre-commit, pytest) and CD (acc, then prd after approval, through GitHub OIDC)
presentations/       the architecture slide (html-deck)
tests/               unit tests, one file per module
docs/                design and findings
databricks.yml       bundle targets dev, acc and prd
project_config.yml   catalog, schema, volume and model services per environment; the agent's limits
prompts/             the agent's system prompt and tool guidance
```

## Course community

Join the [LLMOps course Discord](https://discord.gg/V4XRYcBFDE) with the Discord username given at
registration.
