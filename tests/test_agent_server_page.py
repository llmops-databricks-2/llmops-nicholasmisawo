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


def test_page_suggests_the_question_about_entities_reporting_both_years() -> None:
    """Asking which entities reported both 2024 and 2025 FCRs is one click from the empty chat."""
    assert '"Which entities reported both 2024 and 2025 FCRs?"' in ASK_PAGE


def test_page_charts_genie_results_with_chartjs() -> None:
    """A Genie result table is drawn as a chart under the answer, and kept with the message to redraw on reload."""
    assert "Chart.js/4.4.1/chart.umd.min.js" in ASK_PAGE
    assert "...genieTables(output).map(chartFor)" in ASK_PAGE
    assert "(message.charts || []).forEach" in ASK_PAGE


def test_page_never_charts_years_or_links_as_measures() -> None:
    """A reporting_year is a label and a file_url is neither, so neither is drawn as a bar's height."""
    assert "!/year/i.test(c.name)" in ASK_PAGE
    assert "!/url|link/i.test(c.name)" in ASK_PAGE


def test_page_lists_fcrs_genie_returns_with_a_file_url_as_sources() -> None:
    """A register answer links each FCR Genie found, even if the model forgot to."""
    assert 'column("file_url")' in ASK_PAGE


def test_page_links_year_and_page_markers_to_the_passage_a_tool_returned() -> None:
    """A marker such as 【2024-p 17】 becomes a link to that year's page when a tool returned it, else is dropped."""
    assert "function linkCitations(text, passages = [])" in ASK_PAGE
    assert "renderAnswer(message.text, message.passages || [])" in ASK_PAGE


def test_page_offers_to_ask_a_failed_question_again() -> None:
    """A failed answer, or one that ran out of tool calls, can be resent in place with one click."""
    assert '"↻ Ask again"' in ASK_PAGE
    assert "conversation.messages.splice(at - 1, 2)" in ASK_PAGE


def test_page_recognises_the_agents_out_of_tool_calls_answer() -> None:
    """The page's copy of the agent's fallback answer must match the agent's, or Ask again never shows."""
    from fcr_curator.agent import NO_ANSWER

    page_prefix = re.search(r'const NO_ANSWER = "([^"]+)"', ASK_PAGE).group(1)
    assert NO_ANSWER.startswith(page_prefix)


def test_page_flags_figures_no_tool_returned() -> None:
    """An amount the answer states but no tool returned is shown as unchecked: it was likely made up."""
    assert "reply.unchecked = uncheckedFigures(reply.text, returned)" in ASK_PAGE
    assert "Treat them as unchecked." in ASK_PAGE


def test_page_charts_an_answer_table_only_when_every_figure_came_from_a_tool() -> None:
    """A chart lends weight to numbers, so a table is charted only when all of them were returned by a tool."""
    assert "if (!figures.every((figure) => returnedBy(figure, returned))) return null;" in ASK_PAGE


def test_page_does_not_flag_a_difference_of_two_returned_figures() -> None:
    """Eligible capital minus the ECR (1,757.3 - 717.1 = 1,040.2) is worked out, not made up."""
    assert "[first - second, first + second]" in ASK_PAGE
