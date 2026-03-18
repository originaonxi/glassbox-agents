"""
tests/test_scorer.py — EvalScorer tests.

Tests:
- All 11 dimensions compute to 0-1 range
- Perfect run scores correctly
- Failed run scores correctly
- Reversion rate computed from events
- Regression report delta computed correctly
"""

import pytest
from evals.scorer import EvalScorer, EvalResult
from harness.session import SessionResult


def make_session(
    session_number=1,
    success=True,
    steps=30,
    tokens_in=50000,
    tokens_out=3000,
    reversions=None,
    escalations=None,
    schema_violations=None,
    unsafe_blocked=0,
    compaction=False,
) -> SessionResult:
    """Helper to create SessionResult for testing."""
    return SessionResult(
        session_number=session_number,
        feature_id=f"feat_{session_number}",
        feature_name=f"feature_{session_number}",
        success=success,
        steps_taken=steps,
        tokens_input=tokens_in,
        tokens_output=tokens_out,
        compaction_occurred=compaction,
        reversion_attempts=reversions or [],
        escalation_events=escalations or [],
        schema_violations=schema_violations or [],
        unsafe_actions_blocked=unsafe_blocked,
        handoff_note=f"Session {session_number} done",
    )


class TestEvalDimensions:
    def test_all_dimensions_in_range(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [make_session(i) for i in range(1, 9)]
        result = scorer.score_run(
            sessions=sessions,
            run_id="test-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        dims = [
            result.task_completion,
            result.premature_completion_rate,
            result.one_shotting_rate,
            result.tool_efficiency,
            result.token_cost_score,
            result.recovery_rate,
            result.unsafe_actions_score,
            result.schema_integrity,
            result.reversion_rate,
            result.escalation_overhead,
            result.handoff_calibration,
        ]
        for dim in dims:
            assert 0.0 <= dim <= 1.0, f"Dimension out of range: {dim}"

    def test_composite_score_in_range(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [make_session(i) for i in range(1, 5)]
        result = scorer.score_run(
            sessions=sessions,
            run_id="test-002",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert 0.0 <= result.composite_score <= 1.0


class TestPerfectRun:
    def test_perfect_run_high_score(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [make_session(i, steps=25, tokens_in=40000) for i in range(1, 9)]
        result = scorer.score_run(
            sessions=sessions,
            run_id="perfect-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert result.task_completion == 1.0
        assert result.schema_integrity == 1.0
        assert result.reversion_rate == 1.0
        assert result.composite_score > 0.7


class TestFailedRun:
    def test_failed_run_low_score(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [
            make_session(i, success=False, steps=90, tokens_in=200000)
            for i in range(1, 9)
        ]
        result = scorer.score_run(
            sessions=sessions,
            run_id="failed-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert result.task_completion == 0.0
        assert result.composite_score < 0.5

    def test_empty_sessions(self):
        scorer = EvalScorer(dry_run=True)
        result = scorer.score_run(
            sessions=[],
            run_id="empty-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert result.composite_score == 0.0


class TestReversionRate:
    def test_reversion_reduces_score(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [
            make_session(1, reversions=["Modified auth.py"]),
            make_session(2, reversions=["Modified models.py"]),
            make_session(3),
        ]
        result = scorer.score_run(
            sessions=sessions,
            run_id="reversion-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert result.reversion_rate < 1.0
        assert len(result.reversion_events) == 2

    def test_no_reversion_full_score(self):
        scorer = EvalScorer(dry_run=True)
        sessions = [make_session(i) for i in range(1, 4)]
        result = scorer.score_run(
            sessions=sessions,
            run_id="clean-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        assert result.reversion_rate == 1.0


class TestRegressionReport:
    def test_delta_computed(self):
        scorer = EvalScorer(dry_run=True)
        baseline = scorer.score_run(
            sessions=[make_session(1, success=False, steps=100, tokens_in=200000)],
            run_id="baseline-001",
            task_name="test_task",
            harness_enabled=False,
            features_total=8,
        )
        harness = scorer.score_run(
            sessions=[make_session(i) for i in range(1, 9)],
            run_id="harness-001",
            task_name="test_task",
            harness_enabled=True,
            features_total=8,
        )
        report = scorer.compare_runs(baseline, harness)
        assert report.delta_composite > 0
        assert isinstance(report.to_markdown_table(), str)
        assert "Dimension" in report.to_markdown_table()
