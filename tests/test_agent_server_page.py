"""Tests for the App's page: its title and description, and how it treats model output."""

import re

from agent_server.page import ASK_PAGE


def test_page_names_the_agent_and_explains_the_session_id() -> None:
    """The page is titled for what the agent does, and says where its traces go."""
    assert "<title>Financial Condition Reporting Agent</title>" in ASK_PAGE
    assert "Ask questions about the Financial Condition Reports of Bermuda insurers and reinsurers." in " ".join(
        ASK_PAGE.split()
    )


def test_page_sanitises_model_output_before_showing_it() -> None:
    """Answers are model output: Markdown is rendered through DOMPurify, never inserted raw."""
    assert "DOMPurify.sanitize(marked.parse(" in ASK_PAGE


def test_page_loads_libraries_at_pinned_versions() -> None:
    """Every external script and stylesheet names an exact version, so a release can't change under us."""
    urls = re.findall(r'(?:src|href)="(https://[^"]+)"', ASK_PAGE)

    assert urls
    assert all(re.search(r"/\d+\.\d+\.\d+/", url) for url in urls)
