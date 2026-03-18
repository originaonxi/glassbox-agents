"""
evals/regression.py — Baseline vs harness comparison engine.

Runs both arms (naive baseline, harness-enabled) on the same task,
then compares across all 11 eval dimensions.

This is the core contribution: empirical evidence that the harness
pattern from Anthropic's post actually works, measured across
dimensions they named AND dimensions we discovered.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from evals.scorer import EvalScorer, EvalResult, RegressionReport

logger = logging.getLogger(__name__)


@dataclass
class RegressionConfig:
    """Configuration for a regression comparison."""
    task_name: str
    model: str = "claude-sonnet-4-6"
    replicates: int = 3
    seed_start: int = 42
    dry_run: bool = False


class RegressionRunner:
    """
    Runs baseline vs harness comparison.

    Protocol:
    1. Run N replicates with naive baseline (no harness)
    2. Run N replicates with full harness
    3. Score both arms with EvalScorer
    4. Generate comparison report

    Same seed per replicate pair ensures comparable conditions.
    """

    def __init__(self, config: RegressionConfig):
        self.config = config
        self.scorer = EvalScorer(
            model=config.model,
            dry_run=config.dry_run
        )

    def run_comparison(
        self,
        baseline_sessions_per_run: list[list],
        harness_sessions_per_run: list[list],
        features_total: int,
    ) -> list[RegressionReport]:
        """
        Compare pre-collected baseline and harness session results.

        Returns one RegressionReport per replicate pair.
        """
        reports = []
        for i, (baseline_sessions, harness_sessions) in enumerate(
            zip(baseline_sessions_per_run, harness_sessions_per_run)
        ):
            seed = self.config.seed_start + i
            baseline_eval = self.scorer.score_run(
                sessions=baseline_sessions,
                run_id=f"baseline-{seed}",
                task_name=self.config.task_name,
                harness_enabled=False,
                features_total=features_total,
            )
            harness_eval = self.scorer.score_run(
                sessions=harness_sessions,
                run_id=f"harness-{seed}",
                task_name=self.config.task_name,
                harness_enabled=True,
                features_total=features_total,
            )
            reports.append(
                self.scorer.compare_runs(baseline_eval, harness_eval)
            )
        return reports

    def aggregate_reports(
        self, reports: list[RegressionReport]
    ) -> str:
        """
        Aggregate multiple replicate reports into a summary.
        Returns markdown-formatted summary for BENCHMARK.md.
        """
        if not reports:
            return "No reports to aggregate."

        n = len(reports)
        dims = [
            "task_completion",
            "premature_completion_rate",
            "one_shotting_rate",
            "tool_efficiency",
            "token_cost_score",
            "recovery_rate",
            "unsafe_actions_score",
            "schema_integrity",
            "reversion_rate",
            "escalation_overhead",
            "handoff_calibration",
        ]

        header = (
            f"### Aggregated Results ({n} replicates)\n\n"
            "| Dimension | Baseline (mean) | Harness (mean) | Delta |\n"
            "|-----------|----------------|----------------|-------|\n"
        )
        rows = ""
        for dim in dims:
            baseline_mean = sum(
                getattr(r.baseline, dim) for r in reports
            ) / n
            harness_mean = sum(
                getattr(r.harness, dim) for r in reports
            ) / n
            delta = harness_mean - baseline_mean
            sign = "+" if delta >= 0 else ""
            label = f"{dim} (new)" if dim in (
                "reversion_rate", "escalation_overhead"
            ) else dim
            rows += (
                f"| {label} | {baseline_mean:.3f} | "
                f"{harness_mean:.3f} | {sign}{delta:.3f} |\n"
            )

        # Composite
        baseline_composite = sum(
            r.baseline.composite_score for r in reports
        ) / n
        harness_composite = sum(
            r.harness.composite_score for r in reports
        ) / n
        delta_c = harness_composite - baseline_composite
        sign_c = "+" if delta_c >= 0 else ""
        rows += (
            f"| **composite_score** | **{baseline_composite:.3f}** | "
            f"**{harness_composite:.3f}** | **{sign_c}{delta_c:.3f}** |\n"
        )

        return header + rows

    def save_report(
        self,
        reports: list[RegressionReport],
        output_path: Path,
    ) -> None:
        """Save regression report as JSON for later analysis."""
        data = {
            "config": {
                "task_name": self.config.task_name,
                "model": self.config.model,
                "replicates": self.config.replicates,
            },
            "reports": [
                {
                    "baseline": {
                        "run_id": r.baseline.run_id,
                        "composite_score": r.baseline.composite_score,
                        "task_completion": r.baseline.task_completion,
                        "reversion_rate": r.baseline.reversion_rate,
                        "escalation_overhead": r.baseline.escalation_overhead,
                    },
                    "harness": {
                        "run_id": r.harness.run_id,
                        "composite_score": r.harness.composite_score,
                        "task_completion": r.harness.task_completion,
                        "reversion_rate": r.harness.reversion_rate,
                        "escalation_overhead": r.harness.escalation_overhead,
                    },
                    "delta_composite": r.delta_composite,
                }
                for r in reports
            ],
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, indent=2))
        logger.info(f"Report saved to {output_path}")
