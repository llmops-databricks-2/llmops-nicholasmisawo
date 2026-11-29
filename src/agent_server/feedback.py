"""Thumbs up or down from the App's chat page, recorded in MLflow against the answer's trace.

The page asks /responses for each answer's trace id (the x-mlflow-return-trace-id header), and sends it back
with the reader's verdict. The verdict is logged as a HUMAN assessment named user_feedback on that trace, so
it sits next to the evaluation scores in the experiment and can be searched like them.

The reader is identified by Databricks' X-Forwarded-User header (an opaque user id), not their email: the
id is enough to tell reviewers apart, and keeps an address out of the trace tables.
"""

from dataclasses import dataclass
from typing import Any

import mlflow
from mlflow.entities import AssessmentSource, AssessmentSourceType

FEEDBACK_NAME = "user_feedback"
VERDICTS = {"up": True, "down": False}
MAX_COMMENT_CHARS = 1000
ANONYMOUS = "app-user"  # When the request carries no user header (a local run)


@dataclass(frozen=True)
class UserFeedback:
    """A reader's verdict on one answer: whether it helped, and why if they said."""

    trace_id: str
    helpful: bool
    comment: str | None = None


def parse_feedback(body: dict[str, Any]) -> UserFeedback:
    """Return the feedback in a request body; ValueError naming what's wrong if it isn't usable."""
    trace_id = str(body.get("trace_id") or "").strip()
    if not trace_id:
        raise ValueError("trace_id is required: the answer's trace, from /responses' metadata")
    verdict = body.get("value")
    if verdict not in VERDICTS:
        raise ValueError(f"value must be one of {sorted(VERDICTS)}, not {verdict!r}")
    comment = str(body.get("comment") or "").strip()[:MAX_COMMENT_CHARS] or None
    return UserFeedback(trace_id, VERDICTS[verdict], comment)


def record_feedback(feedback: UserFeedback, user_id: str | None) -> None:
    """Log the feedback on its trace as a human assessment named user_feedback."""
    mlflow.log_feedback(
        trace_id=feedback.trace_id,
        name=FEEDBACK_NAME,
        value=feedback.helpful,
        rationale=feedback.comment,
        source=AssessmentSource(source_type=AssessmentSourceType.HUMAN, source_id=user_id or ANONYMOUS),
    )
