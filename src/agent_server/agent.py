"""The FCR agent behind the App's Responses API, built once when the App starts.

Settings come from the App's environment, which the bundle sets (resources/agent_app.yml):

| Variable | Is |
|---|---|
| FCR_ENV | The target: dev, acc or prd, selecting project_config.yml's section |
| GENIE_SPACE_ID | The target's Genie space, deployed by the same bundle |
| GIT_SHA | The deployed commit, tagged on every trace |

Databricks Apps sets DATABRICKS_APP_NAME, which the agent tags each trace with as its deployment.
"""

# The runtime identity must be in place before MLflow or the agent creates a client, so imports are ordered.
# isort: off
import os

from fcr_curator.config import load_config
from agent_server.auth import use_runtime_identity

ENV = os.getenv("FCR_ENV", "dev")
config = load_config("project_config.yml", env=ENV)
use_runtime_identity(config)

from collections.abc import Generator  # noqa: E402

from mlflow.genai.agent_server import invoke, stream  # noqa: E402
from mlflow.types.responses import (  # noqa: E402
    ResponsesAgentRequest,
    ResponsesAgentResponse,
    ResponsesAgentStreamEvent,
)

from fcr_curator.agent import FCRAgent  # noqa: E402
from fcr_curator.tracing import use_experiment  # noqa: E402
# isort: on

use_experiment(config, config.experiment_name)
agent = FCRAgent.from_config(config, ENV, os.getenv("GENIE_SPACE_ID"))


@invoke()
def invoke_handler(request: ResponsesAgentRequest) -> ResponsesAgentResponse:
    """Answer a Responses API request; custom_inputs may carry session_id and request_id."""
    return agent.predict(request)


@stream()
def stream_handler(request: ResponsesAgentRequest) -> Generator[ResponsesAgentStreamEvent, None, None]:
    """Stream the turn's output items once it's done (the loop isn't streamed token by token)."""
    yield from agent.predict_stream(request)
