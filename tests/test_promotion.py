"""Tests for promoting dev's FCR data into acc or prd: what's copied, and how a failed copy is reported."""

from types import SimpleNamespace

import pytest
from databricks.sdk.service.sql import StatementState

from fcr_curator.promotion import Promotion, run_statements

PROMOTION = Promotion(source_schema="llmops_dev.nicholasmisawo", target_schema="llmops_acc.nicholasmisawo")


def test_promotion_deep_clones_the_three_tables_the_app_needs() -> None:
    """The knowledge base, register and entity list are copied from dev into the target schema."""
    clones = [statement for statement in PROMOTION.statements() if "DEEP CLONE" in statement]

    assert clones == [
        f"CREATE OR REPLACE TABLE llmops_acc.nicholasmisawo.{table} DEEP CLONE llmops_dev.nicholasmisawo.{table}"
        for table in ("fcr_knowledge_base", "fcr_register", "dim_fcr_entities")
    ]


def test_promotion_turns_on_the_change_data_feed_the_lakebase_sync_reads() -> None:
    """Each copy has its Change Data Feed on, or the synced table can't follow it."""
    feeds = [statement for statement in PROMOTION.statements() if "enableChangeDataFeed = true" in statement]

    assert len(feeds) == 3


def test_promotion_refuses_to_copy_a_schema_onto_itself() -> None:
    """Run in dev, the job would clone each table over itself; it fails instead."""
    with pytest.raises(ValueError, match="Nothing to promote"):
        Promotion(source_schema="llmops_dev.nicholasmisawo", target_schema="llmops_dev.nicholasmisawo")


def statement(state: StatementState, error: str | None = None) -> SimpleNamespace:
    """Build a Statement Execution API response in the given state."""
    status = SimpleNamespace(state=state, error=SimpleNamespace(message=error) if error else None)
    return SimpleNamespace(statement_id="st-1", status=status)


def test_run_statements_waits_for_a_long_clone_to_finish() -> None:
    """A clone still running after the inline wait is polled until it succeeds."""
    polls = [statement(StatementState.RUNNING), statement(StatementState.SUCCEEDED)]
    api = SimpleNamespace(
        execute_statement=lambda **kwargs: statement(StatementState.PENDING),
        get_statement=lambda statement_id: polls.pop(0),
    )

    run_statements(SimpleNamespace(statement_execution=api), "wh", ["CREATE ..."], sleep=lambda seconds: None)

    assert polls == []


def test_run_statements_names_the_statement_and_error_that_failed() -> None:
    """A missing grant on dev's tables surfaces as the statement and Databricks' own message."""
    api = SimpleNamespace(
        execute_statement=lambda **kwargs: statement(StatementState.FAILED, "User does not have SELECT"),
        get_statement=None,
    )

    with pytest.raises(RuntimeError, match="DEEP CLONE.*does not have SELECT"):
        run_statements(SimpleNamespace(statement_execution=api), "wh", ["CREATE OR REPLACE TABLE t DEEP CLONE s"])
