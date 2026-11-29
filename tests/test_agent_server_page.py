"""Tests for the App's page: its title and description, and how it treats model output."""

import re

from agent_server.page import ASK_PAGE


def test_page_names_the_agent_and_explains_the_session_id() -> None:
    """The page is titled for what the agent does, and says where its traces go."""
    assert "<title>Financial Condition Reporting Agent</title>" in ASK_PAGE
    assert "Ask questions about the Financial Condition Reports of Bermuda insurers and " in ASK_PAGE
    assert "reinsurers. Each answer is traced in MLflow; the session id above finds this conversation's" in ASK_PAGE


def test_page_sanitises_model_output_before_showing_it() -> None:
    """Answers are model output: Markdown is rendered through DOMPurify, never inserted raw."""
    assert "DOMPurify.sanitize(marked.parse(" in ASK_PAGE


def test_page_loads_libraries_at_pinned_versions() -> None:
    """Every external script and stylesheet names an exact version, so a release can't change under us."""
    urls = re.findall(r'(?:src|href)="(https://[^"]+)"', ASK_PAGE)

    assert urls
    assert all(re.search(r"/\d+\.\d+\.\d+/", url) for url in urls)


def test_page_keeps_one_conversation_per_session_across_reloads() -> None:
    """A conversation is one session id, sent with every question and kept in the browser, so follow-ups build on it."""
    assert "custom_inputs: { session_id: conversation.session" in ASK_PAGE
    assert "localStorage" in ASK_PAGE


def test_page_asks_for_each_answers_trace_id_to_attach_feedback() -> None:
    """Thumbs up and down need the answer's trace, which /responses returns only when asked."""
    assert '"x-mlflow-return-trace-id": "true"' in ASK_PAGE
    assert 'fetch("feedback"' in ASK_PAGE


def test_page_tells_the_user_to_reload_when_the_apps_sign_in_lapses() -> None:
    """A 401 from Databricks after the App restarts means reload, not a cryptic empty error."""
    assert "Reload the page" in ASK_PAGE


def test_page_lists_sessions_with_rename_move_and_delete() -> None:
    """The side panel is titled Sessions, and each session's menu renames, reorders or deletes it."""
    assert '<div class="side-label">Sessions</div>' in ASK_PAGE
    for action in ('["Rename"', '["Move up"', '["Move down"', '["Delete"'):
        assert action in ASK_PAGE
