"""Tests for the chat page's feedback: what a usable verdict is, and how it's recorded in MLflow."""

from unittest.mock import patch

import pytest
from mlflow.entities import AssessmentSourceType

from agent_server.feedback import ANONYMOUS, FEEDBACK_NAME, UserFeedback, parse_feedback, record_feedback


@pytest.mark.parametrize(("value", "helpful"), [("up", True), ("down", False)])
def test_parse_feedback_reads_thumbs_up_and_down(value: str, helpful: bool) -> None:
    """A thumbs up is helpful, a thumbs down isn't."""
    assert parse_feedback({"trace_id": "tr-1", "value": value}) == UserFeedback("tr-1", helpful)


@pytest.mark.parametrize(
    ("body", "complaint"),
    [({"value": "up"}, "trace_id"), ({"trace_id": "tr-1", "value": "maybe"}, "value must be")],
)
def test_parse_feedback_refuses_a_body_it_cant_record(body: dict, complaint: str) -> None:
    """Without the answer's trace, or with an unknown verdict, nothing can be recorded."""
    with pytest.raises(ValueError, match=complaint):
        parse_feedback(body)


def test_parse_feedback_keeps_a_comment_within_its_limit() -> None:
    """A comment is trimmed and capped, so a pasted essay can't bloat the trace tables."""
    feedback = parse_feedback({"trace_id": "tr-1", "value": "down", "comment": "  " + "x" * 2000})

    assert feedback.comment == "x" * 1000


def test_record_feedback_logs_a_human_assessment_on_the_answers_trace() -> None:
    """The verdict lands on the trace as user_feedback, from the signed-in user's id."""
    with patch("agent_server.feedback.mlflow.log_feedback") as log_feedback:
        record_feedback(UserFeedback("tr-1", True, "Cited the right page"), "user-42")

    call = log_feedback.call_args.kwargs
    assert (call["trace_id"], call["name"], call["value"], call["rationale"]) == (
        "tr-1",
        FEEDBACK_NAME,
        True,
        "Cited the right page",
    )
    assert (call["source"].source_type, call["source"].source_id) == (AssessmentSourceType.HUMAN, "user-42")


def test_record_feedback_names_an_anonymous_source_without_a_user_header() -> None:
    """A local run has no Databricks user header; the feedback is still recorded."""
    with patch("agent_server.feedback.mlflow.log_feedback") as log_feedback:
        record_feedback(UserFeedback("tr-1", False), None)

    assert log_feedback.call_args.kwargs["source"].source_id == ANONYMOUS
