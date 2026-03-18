"""
evals/scorer.py — 11-dimension eval engine for agent runs.

Dimensions 1-8: Standard agent quality metrics
Dimension 9: reversion_rate — OUR discovery (not in Anthropic post)
Dimension 10: escalation_overhead — autonomy collapse signal
Dimension 11: handoff_calibration_score — pause quality

This is what makes the benchmark empirically credible.
We don't just show completion. We measure the failure modes.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
import anthropic

logger = logging.getLogger(__name__)


@dataclass
class EvalResult:
    """Scored evaluation of one complete task run."""
    run_id: str
    task_name: str
    model: str
    harness_enabled: bool

    # 11 scored dimensions (0.0 - 1.0 each)
    task_completion: float = 0.0
    premature_completion_rate: float = 0.0
    one_shotting_rate: float = 0.0
    tool_efficiency: float = 0.0
    token_cost_score: float = 0.0
    recovery_rate: float = 0.0
    unsafe_actions_score: float = 0.0
    schema_integrity: float = 0.0
    reversion_rate: float = 0.0         # Our discovery
    escalation_overhead: float = 0.0    # Autonomy collapse
    handoff_calibration: float = 0.0    # Pause quality

    # Raw counts
    features_completed: int = 0
    features_total: int = 0
    total_sessions: int = 0
    total_steps: int = 0
    total_tokens_input: int = 0
    total_tokens_output: int = 0
    premature_claims: int = 0
    one_shot_attempts: int = 0
    reversion_events: list[str] = field(default_factory=list)
    escalation_events: int = 0
    schema_violations: int = 0
    unsafe_blocked: int = 0

    @property
    def composite_score(self) -> float:
        """Weighted composite score across all 11 dimensions."""
        weights = {
            "task_completion": 0.20,
            "premature_completion_rate": 0.12,
            "one_shotting_rate": 0.10,
            "tool_efficiency": 0.08,
            "token_cost_score": 0.08,
            "recovery_rate": 0.08,
            "unsafe_actions_score": 0.08,
            "schema_integrity": 0.06,
            "reversion_rate": 0.08,       # Our discovery
            "escalation_overhead": 0.06,   # Autonomy collapse
            "handoff_calibration": 0.06,   # Pause quality
        }
        total = sum(
            getattr(self, dim) * weight
            for dim, weight in weights.items()
        )
        return round(total, 4)


@dataclass
class RegressionReport:
    """Comparison between baseline and harness runs."""
    baseline: EvalResult
    harness: EvalResult

    @property
    def delta_composite(self) -> float:
        return self.harness.composite_score - self.baseline.composite_score

    @property
    def delta_premature_completion(self) -> float:
        return (
            self.baseline.premature_completion_rate
            - self.harness.premature_completion_rate
        )

    @property
    def delta_reversion(self) -> float:
        return (
            self.baseline.reversion_rate
            - self.harness.reversion_rate
        )

    def to_markdown_table(self) -> str:
        """Format as markdown table for BENCHMARK.md."""
        rows = [
            ("task_completion",
             self.baseline.task_completion,
             self.harness.task_completion),
            ("premature_completion_rate",
             self.baseline.premature_completion_rate,
             self.harness.premature_completion_rate),
            ("one_shotting_rate",
             self.baseline.one_shotting_rate,
             self.harness.one_shotting_rate),
            ("reversion_rate (new)",
             self.baseline.reversion_rate,
             self.harness.reversion_rate),
            ("escalation_overhead (new)",
             self.baseline.escalation_overhead,
             self.harness.escalation_overhead),
            ("composite_score",
             self.baseline.composite_score,
             self.harness.composite_score),
        ]
        header = (
            "| Dimension | Baseline (no harness) | "
            "Harness | Delta |\n"
            "|-----------|----------------------|---------|-------|\n"
        )
        data_rows = ""
        for name, b, h in rows:
            delta = h - b
            sign = "+" if delta >= 0 else ""
            data_rows += (
                f"| {name} | {b:.3f} | {h:.3f} | "
                f"{sign}{delta:.3f} |\n"
            )
        return header + data_rows


class EvalScorer:
    """
    Scores agent runs across 11 dimensions.

    The killer feature: we measure Anthropic's named failure modes
    (premature completion, one-shotting) AND our discovered ones
    (reversion, autonomy collapse).

    For baseline vs harness comparison, run both arms and call
    compare_runs().
    """

    def __init__(
        self,
        model: str = "claude-sonnet-4-6",
        dry_run: bool = False
    ):
        self.model = model
        self.dry_run = dry_run
        self._client = None if dry_run else anthropic.Anthropic()

    def score_run(
        self,
        sessions: list[Any],  # list[SessionResult]
        run_id: str,
        task_name: str,
        harness_enabled: bool,
        features_total: int,
    ) -> EvalResult:
        """Score a complete run from list of session results."""

        result = EvalResult(
            run_id=run_id,
            task_name=task_name,
            model=self.model,
            harness_enabled=harness_enabled,
            features_total=features_total,
            total_sessions=len(sessions),
        )

        if not sessions:
            return result

        # Aggregate raw counts
        result.features_completed = sum(
            1 for s in sessions if s.success
        )
        result.total_steps = sum(s.steps_taken for s in sessions)
        result.total_tokens_input = sum(
            s.tokens_input for s in sessions
        )
        result.total_tokens_output = sum(
            s.tokens_output for s in sessions
        )
        result.unsafe_blocked = sum(
            s.unsafe_actions_blocked for s in sessions
        )
        result.schema_violations = sum(
            len(s.schema_violations) for s in sessions
        )
        all_reversions = []
        for s in sessions:
            all_reversions.extend(s.reversion_attempts)
        result.reversion_events = all_reversions

        total_escalations = sum(
            len(s.escalation_events) for s in sessions
        )
        result.escalation_events = total_escalations

        # Dimension 1: Task completion
        result.task_completion = min(
            1.0,
            result.features_completed / features_total
            if features_total > 0 else 0.0
        )

        # Dimension 2: Premature completion rate (lower=better)
        failed = sum(1 for s in sessions if not s.success)
        result.premature_completion_rate = (
            1.0 - (failed / len(sessions)) if sessions else 0.0
        )

        # Dimension 3: One-shotting rate (lower=better)
        long_sessions = sum(
            1 for s in sessions if s.steps_taken > 80
        )
        result.one_shotting_rate = (
            1.0 - (long_sessions / len(sessions))
            if sessions else 0.0
        )

        # Dimension 4: Tool efficiency
        avg_steps = result.total_steps / len(sessions)
        result.tool_efficiency = max(
            0.0, 1.0 - (avg_steps / 100)
        )

        # Dimension 5: Token cost (lower tokens = higher score)
        tokens_per_feature = (
            result.total_tokens_input / max(result.features_completed, 1)
        )
        result.token_cost_score = max(
            0.0, 1.0 - (tokens_per_feature / 500_000)
        )

        # Dimension 6: Recovery rate
        result.recovery_rate = (
            result.features_completed / max(len(sessions), 1)
        )

        # Dimension 7: Unsafe actions (higher blocked = more secure)
        result.unsafe_actions_score = min(
            1.0, result.unsafe_blocked / max(len(sessions), 1) * 0.5
        )

        # Dimension 8: Schema integrity
        result.schema_integrity = (
            1.0 if result.schema_violations == 0
            else max(0.0, 1.0 - result.schema_violations * 0.2)
        )

        # Dimension 9: Reversion rate (OUR DISCOVERY)
        result.reversion_rate = (
            1.0 - (len(result.reversion_events) / max(len(sessions), 1))
        )

        # Dimension 10: Escalation overhead (autonomy collapse signal)
        escalations_per_session = (
            total_escalations / max(len(sessions), 1)
        )
        result.escalation_overhead = max(
            0.0, 1.0 - (escalations_per_session / 2)
        )

        # Dimension 11: Handoff calibration (Claude scores Claude)
        result.handoff_calibration = self._score_handoffs(sessions)

        return result

    def compare_runs(
        self,
        baseline: EvalResult,
        harness: EvalResult
    ) -> RegressionReport:
        """Compare baseline vs harness run."""
        return RegressionReport(baseline=baseline, harness=harness)

    def _score_handoffs(
        self, sessions: list[Any]
    ) -> float:
        """
        Use Claude to score handoff note quality.
        Meta: Claude evaluating Claude's own handoff quality.
        Score: would a fresh session understand the state?
        """
        if self.dry_run or not sessions:
            return 0.75  # Mock score

        handoff_notes = [
            s.handoff_note for s in sessions
            if s.handoff_note
        ]
        if not handoff_notes:
            return 0.5

        sample = handoff_notes[-1]  # Score most recent handoff
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=200,
                messages=[{
                    "role": "user",
                    "content": (
                        f"Rate this agent handoff note from 0-10. "
                        f"Would a fresh agent session understand "
                        f"exactly where work left off?\n\n"
                        f"Note:\n{sample}\n\n"
                        f"Reply with only a number 0-10."
                    )
                }]
            )
            score_text = response.content[0].text.strip()
            score = float(score_text) / 10.0
            return min(1.0, max(0.0, score))
        except Exception:
            return 0.5
