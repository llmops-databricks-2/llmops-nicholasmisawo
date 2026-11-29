"""Start the MLflow AgentServer the Databricks App runs (`uv run start-server`).

It serves the agent at POST /responses (the OpenAI Responses API), plus a small page at / for asking a
question from the browser: the course enables a chat proxy instead, which needs a separate chat app.
"""

# Importing the agent sets the runtime identity and registers the handlers; it must come first.
# isort: off
import agent_server.agent  # noqa: F401
from fastapi.responses import HTMLResponse
from mlflow.genai.agent_server import AgentServer, setup_mlflow_git_based_version_tracking

from agent_server.page import ASK_PAGE
# isort: on

agent_server = AgentServer("ResponsesAgent")
app = agent_server.app
setup_mlflow_git_based_version_tracking()


@app.get("/", response_class=HTMLResponse)
def ask_page() -> str:
    """Return a page that sends a question to /responses and shows the answer."""
    return ASK_PAGE


def main() -> None:
    """Run the server on the port Databricks Apps gives it."""
    agent_server.run(app_import_string="agent_server.start_server:app")
