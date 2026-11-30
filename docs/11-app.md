# 11 The agent as a Databricks App

Lecture 5 for this project: the agent runs as a Databricks App in dev, acc and prd, released by a pipeline that
evaluates it first, signs in to Databricks through GitHub OIDC, and waits for approval before production.

![Architecture](../presentations/architecture/architecture.png)

The slide's source is [`presentations/architecture/architecture.deck.json`](../presentations/architecture/architecture.deck.json),
built with the workbench's `html-deck` skill.

| Piece | Where |
|---|---|
| The App's server | [`src/agent_server/`](../src/agent_server/): MLflow's `AgentServer` at `POST /responses`, a chat page at `/`, and `POST /feedback` |
| The App resource | [`resources/agent_app.yml`](../resources/agent_app.yml): `fcr-nicholasmisawo-<target>`, started with `uv run --no-dev start-server` |
| Grant, deploy, call, stop | [`src/fcr_curator/app_release.py`](../src/fcr_curator/app_release.py), run by [`notebooks/05_app/agent_app_invoke.py`](../notebooks/05_app/agent_app_invoke.py) |
| Jobs, in the order they run | `01_fcr_pipeline` → `02_fcr_agent` → `03_fcr_tracing` → `04_fcr_app` (dev) → `05_fcr_promote_data` → `06_fcr_release` (acc, prd) |
| CI and CD | [`.github/workflows/`](../.github/workflows/): `ci.yml`, `cd.yml`, `deploy-environment.yml` |

## How the App runs

`databricks bundle deploy` creates the App and uploads its source; it doesn't start it. The release notebook then
follows the App lifecycle, as the course's 5.1 does: start the App if it's stopped, wait for any deployment the
start resumed, deploy the uploaded source, wait until the App answers, call it, and stop it again.

The App ships `pyproject.toml` and `uv.lock`, so uv installs exactly the locked dependencies. The first deployment
failed because the lock pinned `certifi` 2026.10.18, below the workspace's floor of 2026.10.19; upgrading only
`certifi` fixed it.

## Identities and permissions

Three identities, kept apart as the lecture recommends:

| Identity | Who | Can do |
|---|---|---|
| GitHub deploy | `sp-deploy-nicholasmisawo-<env>`, through GitHub OIDC | Deploy the bundle and run the release jobs in its environment |
| App | The service principal Databricks creates with each App | Read two UC secrets: nothing else |
| Runtime | `sp-deploy-nicholasmisawo-<env>` again | Everything the agent does: gateway models, Lakebase, Genie, the UC function, traces |

At startup the App reads the runtime service principal's client id and secret from the UC secrets
`<catalog>.<schema>.databricks_client_id` and `databricks_client_secret`, and runs the agent with them
([`src/agent_server/auth.py`](../src/agent_server/auth.py)). The course calls reusing the deploy service principal
at runtime a shortcut, not a production pattern: one identity both deploys and runs. A production setup would give
the runtime its own service principal with only the grants below.

| Grant | To | Why | Granted by |
|---|---|---|---|
| `USE CATALOG`, `USE SCHEMA`, `READ_SECRET` on the two secrets | The App's service principal | To read the runtime credentials | The release notebook, only if missing |
| `SELECT, MODIFY` on the `llmops_otel_*` tables, `SELECT` on the views | The runtime service principal | To write traces; `ALL PRIVILEGES` on the schema isn't enough | Granted ahead, then checked by the release |
| `CAN_RUN` on the Genie space | The runtime service principal | The agent's Genie tool | The bundle (`resources/genie_space.yml`) |
| `CAN_USE` on the App | The runtime service principal | The release job calls the App | The bundle (`resources/agent_app.yml`) |
| `CAN_MANAGE` on the acc and prd Apps | You (`APP_OWNER`) | To see, start and stop them; their service principals own them | The bundle, from a GitHub environment variable that keeps your user name out of the repo |
| `USE SCHEMA` on `llmops_dev.nicholasmisawo`, `SELECT` on its three promoted tables, `READ VOLUME` on `fcr_documents` | The acc and prd service principals | To copy dev's data | Granted once, by hand |

The release grants only what's missing and then checks: granting needs `MANAGE`, which a release's service
principal may not have, so access granted ahead by someone with `MANAGE` lets the release through.

## Calling the App

Apps don't take a personal access token. The caller exchanges its own Databricks token for an OAuth token scoped
to the App (`/oidc/v1/token`), then calls `POST <app url>/responses` with a session and request id in
`custom_inputs`. The release checks for HTTP 200, a non-empty answer that isn't the fallback, and Wilton Re's
two figures, then finds the call's trace in MLflow tagged with the App as its deployment.

A good release once failed with a 502: Databricks reports a deployment done a few seconds before the App's server
listens. The release now waits until the App's page answers, waiting out 502, 503 and 504 for up to three minutes.

## The chat page

The App's page at `/` is a chat, built for proof-checking answers:

- **Sessions** in a side panel, each one conversation with its own memory in Lakebase; rename, move or delete
  from each row's ⋯ menu. They're kept in the browser.
- **Formatted answers**: tables, headings and maths, with model output sanitised before it's shown.
- **Sources** under each answer: links to the FCR page behind each figure, taken from the agent's own tool
  results, so they're there even when the model forgets to link.
- **Register answers link their FCRs**: the prompt asks Genie for each report's year and `file_url`, and the
  page lists any Genie row with a `file_url` under Sources. Page markers the model copies from a tool
  (`【2024‑p 17】`) become links to the page that tool returned. Before this, "Which entities reported both
  2024 and 2025 FCRs?" came back with no links: Genie had returned names and classes only.
- **Charts**: when an answer comes from Genie, its result is drawn under the answer with Chart.js: a count per
  class, say, or for a list of names, how many fall in each class. Years and links are never drawn as bars.
  A table in the answer is charted too, but only when every figure in it came from a tool.
- **Unchecked figures are flagged**: asked for the 2025 ECR trend by insurer, the agent searched two insurers'
  FCRs and then wrote a table for 24, with 44 amounts no tool had returned (dev trace
  `28d4dc9e9900bbcee96b44436461e1d6`). The page now lists such amounts under the answer as unchecked, and the
  prompt says to answer for the insurers looked up and name the ones not checked.
- **Ask again** resends a question whose answer failed or ran out of tool calls.
- **Copy**, and **👍 / 👎**: a vote is logged in MLflow as a `user_feedback` assessment (source HUMAN) on the
  answer's trace, under the reader's Databricks user id rather than their email.

## Release: CI, then acc, then prd

| Workflow | Runs | Does |
|---|---|---|
| `ci.yml` | Every pull request and push to `main` | `pre-commit` (hygiene and ruff), then `pytest` |
| `cd.yml` | By hand, from `main` | acc, then prd once approved, each through `deploy-environment.yml` |
| `deploy-environment.yml` | Called by `cd.yml` | OIDC sign-in, then deploy and run the release |

Each environment's job signs in with GitHub OIDC: GitHub issues a short-lived token for the run, which Databricks
exchanges for the service principal's token under its federation policy. No Databricks secret is stored in GitHub;
`DATABRICKS_HOST` and `DATABRICKS_CLIENT_ID` are variables of the GitHub environment named after the target. The
`prd` environment requires a reviewer's approval and accepts only `main`.

Within a release:

1. **Promote dev's data** (first release, or new data): deploy and run `05_fcr_promote_data`, which snapshots
   dev's knowledge base, register and entity list into the target, syncs Lakebase, indexes it, registers the UC
   function and creates the session table. It runs before the rest of the bundle, because creating the Genie
   space fails unless its tables exist.
2. **Deploy the bundle.**
3. **Run `06_fcr_release`**: trace setup, then evaluation on the dev and holdout cases (registering the agent),
   then App deploy, call and stop. The App is deployed only after evaluation has run, as in the course.

The data pipeline runs only in dev: rerunning it per environment would repeat hours of compute and the SerpAPI
budget. acc and prd get plain snapshots of dev's tables, which depend on nothing in dev once copied.

## Results

| Run | Result |
|---|---|
| dev App (`04_fcr_app`, run `559051560066585`) | Deployed, answered HTTP 200, trace found, stopped |
| acc release ([GitHub run 46284606536](https://github.com/llmops-databricks-2/llmops-nicholasmisawo/actions/runs/46284606536), commit `b79a561`) | OIDC sign-in, data promoted, bundle deployed, evaluated, `llmops_acc.nicholasmisawo.fcr_agent` v1 registered, App called and stopped, in 14 m 52 s |
| acc App trace `d464cfbf0d1f2c64c3bd37cb098aad1e` | OK in 11 s, 7,147 tokens: `get_fcr_details`, then `search_fcr` → `hybrid_search` |
| acc evaluation | `answered` 1.00 on both dev and holdout, the first run with no empty answers |
| acc and prd release ([GitHub run 46322119722](https://github.com/llmops-databricks-2/llmops-nicholasmisawo/actions/runs/46322119722), commit `5eab2e7`) | acc in 17 min, then prd, approved by hand, in 16 min: data promoted and fully re-synced, deployed, evaluated, called, stopped |
| prd App trace `17215ff4df4ae1bccc49b6f6903fe1f9` | OK in 10 s: `search_fcr` → `hybrid_search` (×3), `extract_fcr_content` (×2), figures cited as links |
| prd model | `llmops_prd.nicholasmisawo.fcr_agent` v1, alias `latest-model`; `answered` 0.90 dev, 0.83 holdout; `correctness` 0.67 dev, 0.60 holdout |

The acc answer:

> **Eligible Capital (Tier 1 + Tier 2):** $1,757.3 million [Wilton Re 2024 FCR, p. 15](https://www.wiltonre.bm/wp-content/uploads/2025/04/WREB-Financial-Condition-Report-2024.pdf#page=15)
> **Enhanced Capital Requirement (ECR):** $717.1 million [Wilton Re 2024 FCR, p. 16](https://www.wiltonre.bm/wp-content/uploads/2025/04/WREB-Financial-Condition-Report-2024.pdf#page=16)
> 1,757.3 ÷ 717.1 ≈ 2.45

Both figures cite their page as a link, with plain-text maths. Lecture 4's answers copied tool markers (【…】) and
wrote LaTeX; the prompt now asks for Markdown links and plain maths, and the page turns any leftover marker into a
link.

## What testing found

| Found by | Problem | Fix |
|---|---|---|
| The first deployment | `uv.lock` below the workspace's `certifi` floor | Upgrade `certifi` only |
| Using the chat page | A failed Genie call (`poll_response` with empty ids) ended the whole answer | MCP tool failures go back to the model like any tool error |
| Using the chat page | After the App restarted, the page showed a cryptic JSON error | It says the sign-in lapsed and to reload |
| A release | A 502: the call landed before the App's server listened | Wait until the App answers |
| The first acc release | Genie space created before its tables existed | Promote the data before the rest of the deploy |
| The acc release | Missing `USE SCHEMA`, then `READ VOLUME` on dev; two tables were views | Grants, and snapshots instead of clones |
| The first release from `main` | The synced table couldn't follow a replaced knowledge base, and the sync pipeline was still retrying when a new update was requested | Promotion asks for a full refresh, and a sync first waits for any update in progress |

## Stopping the App

Each release stops its App when done, even if a step fails; `keep_running=true` leaves it up to try the chat page.
Stop it afterwards from **Compute → Apps → Stop**, or `databricks apps stop fcr-nicholasmisawo-<env>`. A stopped
App keeps its deployment and starts again later.
