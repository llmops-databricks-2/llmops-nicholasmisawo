"""Start the MLflow AgentServer the Databricks App runs (`uv run start-server`).

It serves the agent at POST /responses (the OpenAI Responses API), a chat page at / for talking to it from
the browser (the course enables a chat proxy instead, which needs a separate chat app), and POST /feedback
for the page's thumbs up and down (feedback.py).

MLflow's setup_mlflow_git_based_version_tracking names the App's model version from `git rev-parse`, but the
App's source has no .git folder, so it named every version "no-git". The bundle passes the deployed commit as
GIT_SHA instead, and the active model is named from that.
"""

# Importing the agent sets the runtime identity and registers the handlers; it must come first.
# isort: off
import os

import agent_server.agent  # noqa: F401
import mlflow
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from mlflow.genai.agent_server import AgentServer

from agent_server.feedback import parse_feedback, record_feedback
from agent_server.page import ASK_PAGE
# isort: on

agent_server = AgentServer("ResponsesAgent")
app = agent_server.app
mlflow.set_active_model(name=f"{os.getenv('DATABRICKS_APP_NAME', 'local')}-git-{os.getenv('GIT_SHA', 'local')[:8]}")


@app.get("/", response_class=HTMLResponse)
def ask_page() -> str:
    """Return the chat page, which talks to the agent through /responses."""
    return ASK_PAGE


@app.post("/feedback")
async def feedback(request: Request) -> dict[str, str]:
    """Record a reader's thumbs up or down on an answer's trace; 400 if the body isn't usable."""
    try:
        verdict = parse_feedback(await request.json())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    record_feedback(verdict, request.headers.get("x-forwarded-user"))
    return {"status": "recorded"}


def main() -> None:
    """Run the server on the port Databricks Apps gives it."""
    agent_server.run(app_import_string="agent_server.start_server:app")
