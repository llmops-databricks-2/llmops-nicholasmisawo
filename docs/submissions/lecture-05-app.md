# Lecture 5 submission: the agent as a Databricks App, released from dev to prd

Submitted 2026-11-29. **Project:** an assistant over the Financial Condition Reports (FCRs) that BMA-licensed
insurers and reinsurers publish. The design and evidence are in [11 The agent as a Databricks App](../11-app.md).

![Architecture](../../presentations/architecture/architecture.png)

| Assignment item | Delivered | Evidence |
|---|---|---|
| Deploy the agent as a Databricks App | `fcr-nicholasmisawo-<env>` from the bundle (`resources/agent_app.yml`), MLflow `AgentServer` at `/responses`, with `pyproject.toml` and `uv.lock` | Running in dev and acc |
| Configure secret and trace permissions | The App's service principal reads only two UC secrets; the runtime service principal has explicit trace grants and `CAN_RUN` on Genie. Grants are applied only if missing, then checked | [Identities and permissions](../11-app.md#identities-and-permissions) |
| Call the App, verify its answer, inspect the trace | OAuth token exchange for the App, HTTP 200, answer checked, the call's trace found tagged with the App | acc trace `d464cfbf0d1f2c64c3bd37cb098aad1e`, OK in 11 s |
| pre-commit and pytest in CI | `ci.yml` on every pull request and push to `main` | CI on this PR |
| acc → prd with OIDC and production approval | `cd.yml` → `deploy-environment.yml` per environment, GitHub OIDC (no Databricks secret in GitHub), `prd` requires approval and only accepts `main` | acc: [run 46284606536](https://github.com/llmops-databricks-2/llmops-nicholasmisawo/actions/runs/46284606536). prd: after the merge |
| Stop the App when finished | Every release stops its App, even on failure | `fcr-nicholasmisawo-dev` and `-acc` stopped |

## Choices worth reviewing

- **One data pipeline, promoted.** The pipeline runs in dev only; acc and prd get snapshots of its three finished
  tables (`05_fcr_promote_data`), copied by each environment's own service principal before the rest of the
  bundle deploys, because the Genie space needs its tables to exist.
- **The course's runtime shortcut.** The App runs the agent as the deploy service principal, read from UC secrets
  at startup, as the course does. It's noted as a shortcut: production would use a separate runtime principal.
- **Evaluate, then deploy.** `06_fcr_release` runs trace setup, evaluation (registering the agent) and only then
  the App, as the course's `evaluate_deploy_app` does. It doesn't gate on scores: read them before approving prd.
- **A chat page for checking answers**: sessions, formatted answers, sources linking each figure to its FCR page,
  copy, and 👍 / 👎 logged in MLflow as human feedback on the answer's trace.

## What changed after testing

Using the App found two real bugs the automated check didn't: a failed Genie call ended the whole answer, and a
restarted App left the page showing a cryptic error. Releases found four more (a dependency below the workspace's
floor, a startup race, and the promotion's ordering and permissions). Each is in
[What testing found](../11-app.md#what-testing-found), with its fix.

The prompt change for citations shows in acc: both figures in the release's answer link their FCR page, with
plain-text maths, where lecture 4's answers used tool markers and LaTeX.

## What still needs doing

- **prd's first release** runs from `main` after this merges, with your approval in the run.
- **A separate runtime service principal**, instead of the course's shortcut.
- **Monitoring** (lecture 6): the 👍 / 👎 assessments and traces are in Unity Catalog, ready for it.
