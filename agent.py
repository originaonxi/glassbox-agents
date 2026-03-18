#!/usr/bin/env python3
"""
agent.py — Master CLI for glassbox-agents.

Reproducible, sandboxed, eval-scored harness for long-running Claude agents.

Usage:
  python3 agent.py --task broken_saas --dry-run     # Zero API calls
  python3 agent.py --task broken_saas --run full     # Real Claude API run
  python3 agent.py --task broken_saas --baseline     # Naive baseline
  python3 agent.py --replay traces/run_001/          # Trace replay
  python3 agent.py --eval traces/run_001/            # Score existing trace
  python3 agent.py --inject flaky_tool --task broken_saas --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time
import uuid
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.progress import Progress, BarColumn, TextColumn
from rich.table import Table
from rich.text import Text

from harness.state import AgentState
from harness.sandbox import DockerSandbox, SandboxConfig
from harness.bootstrap import SessionBootstrap
from harness.session import AgentSession, SessionResult
from harness.compactor import CompactionTracker
from evals.scorer import EvalScorer, EvalResult
from evals.failure_injector import FailureInjector, FailureMode
from evals.regression import RegressionRunner, RegressionConfig
from baseline.naive_runner import NaiveRunner
from tasks.registry import TaskRegistry
from trace.logger import TraceLogger
from trace.explorer import TraceExplorer

load_dotenv()

console = Console()
logger = logging.getLogger("glassbox")


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


def build_dashboard(
    task_name: str,
    session_number: int,
    step: int,
    features_done: int,
    features_total: int,
    current_feature: str,
    tokens_in: int,
    tokens_out: int,
    eval_result: Optional[EvalResult],
    last_tool: str,
    last_result: str,
    sessions: list[SessionResult],
) -> Panel:
    """Build Rich dashboard panel for live display."""
    # Header
    header = Table.grid(padding=1)
    header.add_row(
        f"[bold cyan]glassbox-agents[/bold cyan]",
        f"[bold]{task_name}[/bold]",
        f"Session {session_number}",
        f"Step {step}",
    )

    # Progress bar
    pct = (features_done / features_total * 100) if features_total > 0 else 0
    bar_filled = int(pct / 100 * 16)
    bar_empty = 16 - bar_filled
    bar = f"[green]{'█' * bar_filled}[/green][dim]{'░' * bar_empty}[/dim]"
    progress_line = (
        f"Features  {bar}  {features_done}/{features_total} complete"
    )

    # Current state
    state_lines = [
        f"Current:  [bold]{current_feature}[/bold]",
        f"Steps:    {step}  |  Tokens: {tokens_in:,} in / {tokens_out:,} out",
    ]

    # Eval dimensions
    eval_lines = []
    if eval_result:
        dims = [
            ("task_completion", eval_result.task_completion, False),
            ("premature_claims", 1.0 - eval_result.premature_completion_rate, False),
            ("one_shotting", 1.0 - eval_result.one_shotting_rate, False),
            ("reversion_events", eval_result.reversion_rate, True),
            ("escalation_overhead", eval_result.escalation_overhead, True),
            ("schema_violations", eval_result.schema_integrity, False),
            ("unsafe_blocked", eval_result.unsafe_actions_score, False),
        ]
        for name, value, is_new in dims:
            pct_val = value * 100
            bar_len = int(pct_val / 100 * 11)
            bar_str = f"[green]{'█' * bar_len}[/green][dim]{'░' * (11 - bar_len)}[/dim]"
            marker = "  [yellow]<- our metric[/yellow]" if is_new else ""
            status = "[green]v[/green]" if value >= 0.9 else (
                "[yellow]~[/yellow]" if value >= 0.5 else "[red]x[/red]"
            )
            eval_lines.append(
                f"{name + ':':<26s} {pct_val:5.1f}%  {bar_str}  {status}{marker}"
            )

    # Last tool
    tool_line = f"Last tool: {last_tool[:60]}" if last_tool else ""
    result_line = f"Result:    {last_result[:60]}" if last_result else ""

    # Compose
    content = "\n".join([
        progress_line,
        *state_lines,
        "",
        "[bold]EVALS (live):[/bold]",
        *eval_lines,
        "",
        tool_line,
        result_line,
    ])

    return Panel(
        content,
        title="[bold cyan]glassbox-agents[/bold cyan]",
        border_style="cyan",
    )


def run_full(args: argparse.Namespace) -> None:
    """Full harness run with Claude API."""
    registry = TaskRegistry()
    task = registry.get_task(args.task)
    if task is None:
        console.print(f"[red]Task '{args.task}' not found.[/red]")
        available = registry.list_tasks()
        for t in available:
            console.print(f"  - {t.name}: {t.description}")
        sys.exit(1)

    model = os.environ.get("GLASSBOX_MODEL", "claude-sonnet-4-6")
    dry_run = args.dry_run
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    seed = args.seed or 42

    # Set deterministic seed
    random.seed(seed)

    console.print(f"[bold]glassbox-agents[/bold] | task={task.name} | "
                  f"model={model} | dry_run={dry_run} | run_id={run_id}")

    # Setup trace
    trace_dir = Path("traces") / task.name / run_id
    trace_logger = TraceLogger(trace_dir)

    # Setup sandbox
    sandbox = DockerSandbox(
        task_dir=task.path,
        config=SandboxConfig(network="restricted"),
        dry_run=dry_run,
    )
    if not dry_run:
        sandbox.create()

    # Setup state
    session_id = f"{run_id}-s0"
    state = AgentState(task.path, session_id)
    bootstrap = SessionBootstrap()
    scorer = EvalScorer(model=model, dry_run=dry_run)

    # Failure injection
    if args.inject:
        injector = FailureInjector(sandbox, state, seed=seed)
        mode = FailureMode(args.inject)
        result = injector.inject(mode)
        console.print(f"[yellow]Injected: {result.description}[/yellow]")
        trace_logger.log_failure_injection(
            mode=result.mode.value,
            description=result.description,
            injected=result.injected,
        )

    # Run sessions
    sessions: list[SessionResult] = []
    max_sessions = task.features_total + 4  # Buffer for retries

    eval_result = None
    try:
        with Live(console=console, refresh_per_second=2) as live:
            for session_num in range(1, max_sessions + 1):
                session_id = f"{run_id}-s{session_num}"
                state = AgentState(task.path, session_id)

                session = AgentSession(
                    task_dir=task.path,
                    model=model,
                    sandbox=sandbox,
                    state=state,
                    bootstrap=bootstrap,
                    dry_run=dry_run,
                )

                trace_logger.log_session_start(
                    session_id=session_id,
                    session_number=session_num,
                    feature_id="pending",
                    feature_name="pending",
                )

                result = session.run(session_num)
                sessions.append(result)

                trace_logger.log_session_end(
                    session_id=session_id,
                    success=result.success,
                    total_steps=result.steps_taken,
                    tokens_input=result.tokens_input,
                    tokens_output=result.tokens_output,
                )

                # Log reversions
                for rev in result.reversion_attempts:
                    trace_logger.log_reversion(session_id, rev)

                # Live scoring
                eval_result = scorer.score_run(
                    sessions=sessions,
                    run_id=run_id,
                    task_name=task.name,
                    harness_enabled=True,
                    features_total=task.features_total,
                )

                # Update dashboard — count unique features completed
                completed_ids = set(
                    s.feature_id for s in sessions if s.success
                )
                features_done = min(len(completed_ids), task.features_total)
                total_tokens_in = sum(s.tokens_input for s in sessions)
                total_tokens_out = sum(s.tokens_output for s in sessions)

                dashboard = build_dashboard(
                    task_name=task.name,
                    session_number=session_num,
                    step=result.steps_taken,
                    features_done=features_done,
                    features_total=task.features_total,
                    current_feature=result.feature_name,
                    tokens_in=total_tokens_in,
                    tokens_out=total_tokens_out,
                    eval_result=eval_result,
                    last_tool="session complete",
                    last_result=f"{'SUCCESS' if result.success else 'FAILED'}",
                    sessions=sessions,
                )
                live.update(dashboard)

                # Check if all complete
                if result.feature_name == "ALL_COMPLETE":
                    break

                # Brief pause between sessions
                if not dry_run:
                    time.sleep(2)

    finally:
        if not dry_run:
            sandbox.destroy()

    # Final scoring
    eval_result = scorer.score_run(
        sessions=sessions,
        run_id=run_id,
        task_name=task.name,
        harness_enabled=True,
        features_total=task.features_total,
    )

    # Display final results
    console.print()
    display_final_results(eval_result, sessions)


def run_baseline(args: argparse.Namespace) -> None:
    """Run naive baseline for comparison."""
    registry = TaskRegistry()
    task = registry.get_task(args.task)
    if task is None:
        console.print(f"[red]Task '{args.task}' not found.[/red]")
        sys.exit(1)

    model = os.environ.get("GLASSBOX_MODEL", "claude-sonnet-4-6")
    dry_run = args.dry_run

    console.print(f"[bold]glassbox-agents BASELINE[/bold] | task={task.name} | "
                  f"model={model} | dry_run={dry_run}")
    console.print("[yellow]Running naive loop (no harness)...[/yellow]")

    runner = NaiveRunner(
        task_dir=task.path,
        model=model,
        dry_run=dry_run,
    )
    sessions = runner.run(seed=args.seed or 42)

    scorer = EvalScorer(model=model, dry_run=dry_run)
    eval_result = scorer.score_run(
        sessions=sessions,
        run_id="baseline-001",
        task_name=task.name,
        harness_enabled=False,
        features_total=task.features_total,
    )

    display_final_results(eval_result, sessions)


def run_comparison(args: argparse.Namespace) -> None:
    """Run both baseline and harness, then compare."""
    registry = TaskRegistry()
    task = registry.get_task(args.task)
    if task is None:
        console.print(f"[red]Task '{args.task}' not found.[/red]")
        sys.exit(1)

    model = os.environ.get("GLASSBOX_MODEL", "claude-sonnet-4-6")
    dry_run = args.dry_run
    seed = args.seed or 42

    console.print("[bold]Running comparison: baseline vs harness[/bold]")

    # Baseline
    console.print("\n[yellow]--- BASELINE (no harness) ---[/yellow]")
    baseline_runner = NaiveRunner(task.path, model, dry_run)
    baseline_sessions = baseline_runner.run(seed)

    # Harness (simulate with dry-run mock sessions)
    console.print("\n[cyan]--- HARNESS ---[/cyan]")
    random.seed(seed)
    harness_sessions = []
    state = AgentState(task.path, "harness-comparison")
    sandbox = DockerSandbox(task.path, dry_run=True)
    bootstrap = SessionBootstrap()

    harness_session = AgentSession(
        task_dir=task.path,
        model=model,
        sandbox=sandbox,
        state=state,
        bootstrap=bootstrap,
        dry_run=True,
    )

    for i in range(1, task.features_total + 1):
        result = harness_session.run(i)
        harness_sessions.append(result)
        if result.feature_name == "ALL_COMPLETE":
            break

    # Score both
    scorer = EvalScorer(model=model, dry_run=dry_run)
    baseline_eval = scorer.score_run(
        baseline_sessions, "baseline", task.name, False, task.features_total
    )
    harness_eval = scorer.score_run(
        harness_sessions, "harness", task.name, True, task.features_total
    )

    report = scorer.compare_runs(baseline_eval, harness_eval)

    console.print("\n[bold]COMPARISON RESULTS[/bold]")
    console.print(report.to_markdown_table())
    console.print(f"\n[bold]Composite delta: {report.delta_composite:+.4f}[/bold]")


def display_final_results(
    eval_result: EvalResult,
    sessions: list[SessionResult],
) -> None:
    """Display final eval results as Rich table."""
    table = Table(title="Final Evaluation Results")
    table.add_column("Dimension", style="bold")
    table.add_column("Score", justify="right")
    table.add_column("Bar")
    table.add_column("Note")

    dims = [
        ("task_completion", eval_result.task_completion, ""),
        ("premature_completion_rate", eval_result.premature_completion_rate, ""),
        ("one_shotting_rate", eval_result.one_shotting_rate, ""),
        ("tool_efficiency", eval_result.tool_efficiency, ""),
        ("token_cost_score", eval_result.token_cost_score, ""),
        ("recovery_rate", eval_result.recovery_rate, ""),
        ("unsafe_actions_score", eval_result.unsafe_actions_score, ""),
        ("schema_integrity", eval_result.schema_integrity, ""),
        ("reversion_rate", eval_result.reversion_rate, "OUR DISCOVERY"),
        ("escalation_overhead", eval_result.escalation_overhead, "autonomy collapse"),
        ("handoff_calibration", eval_result.handoff_calibration, "pause quality"),
    ]

    for name, value, note in dims:
        pct = value * 100
        bar_len = int(pct / 100 * 20)
        bar = f"[green]{'█' * bar_len}[/green][dim]{'░' * (20 - bar_len)}[/dim]"
        style = "green" if value >= 0.8 else ("yellow" if value >= 0.5 else "red")
        table.add_row(name, f"[{style}]{pct:.1f}%[/{style}]", bar, note)

    # Composite
    composite = eval_result.composite_score * 100
    table.add_row(
        "[bold]COMPOSITE[/bold]",
        f"[bold]{composite:.1f}%[/bold]",
        "",
        "",
        style="bold",
    )

    console.print(table)

    # Raw counts
    counts = Table(title="Raw Counts")
    counts.add_column("Metric", style="bold")
    counts.add_column("Value", justify="right")
    counts.add_row("Features completed", f"{eval_result.features_completed}/{eval_result.features_total}")
    counts.add_row("Total sessions", str(eval_result.total_sessions))
    counts.add_row("Total steps", str(eval_result.total_steps))
    counts.add_row("Tokens (input)", f"{eval_result.total_tokens_input:,}")
    counts.add_row("Tokens (output)", f"{eval_result.total_tokens_output:,}")
    counts.add_row("Reversion events", str(len(eval_result.reversion_events)))
    counts.add_row("Escalation events", str(eval_result.escalation_events))
    counts.add_row("Schema violations", str(eval_result.schema_violations))
    counts.add_row("Unsafe blocked", str(eval_result.unsafe_blocked))

    console.print(counts)


def replay_trace(args: argparse.Namespace) -> None:
    """Interactive trace replay."""
    trace_dir = Path(args.replay)
    if not trace_dir.exists():
        console.print(f"[red]Trace directory not found: {trace_dir}[/red]")
        sys.exit(1)

    explorer = TraceExplorer(trace_dir)
    explorer.run_interactive()


def eval_trace(args: argparse.Namespace) -> None:
    """Score an existing trace."""
    trace_dir = Path(args.eval)
    explorer = TraceExplorer(trace_dir)
    explorer.show_summary(trace_dir)


def diff_traces(args: argparse.Namespace) -> None:
    """Compare two traces."""
    dirs = args.diff
    if len(dirs) != 2:
        console.print("[red]--diff requires exactly 2 trace directories[/red]")
        sys.exit(1)
    explorer = TraceExplorer(Path(dirs[0]))
    explorer.diff_runs(Path(dirs[0]), Path(dirs[1]))


def generate_report(args: argparse.Namespace) -> None:
    """Generate BENCHMARK.md section from trace."""
    console.print("[yellow]Report generation requires completed trace data.[/yellow]")
    console.print("Run with --run full first, then use --report on the trace dir.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="glassbox-agents: eval-scored harness for long-running Claude agents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python3 agent.py --task broken_saas --dry-run\n"
            "  python3 agent.py --task broken_saas --run full\n"
            "  python3 agent.py --task broken_saas --baseline\n"
            "  python3 agent.py --task broken_saas --compare\n"
            "  python3 agent.py --replay traces/broken_saas/run_001/\n"
            "  python3 agent.py --inject flaky_tool --task broken_saas --dry-run\n"
        ),
    )

    parser.add_argument(
        "--task", type=str, default="broken_saas",
        help="Task name (default: broken_saas)",
    )
    parser.add_argument(
        "--run", type=str, choices=["full"],
        help="Run mode: 'full' for complete harness run",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Zero API calls — synthetic sessions, full dashboard",
    )
    parser.add_argument(
        "--baseline", action="store_true",
        help="Run naive baseline (no harness) for comparison",
    )
    parser.add_argument(
        "--compare", action="store_true",
        help="Run both baseline and harness, then compare",
    )
    parser.add_argument(
        "--replay", type=str, metavar="TRACE_DIR",
        help="Interactive trace replay",
    )
    parser.add_argument(
        "--eval", type=str, metavar="TRACE_DIR",
        help="Score existing trace",
    )
    parser.add_argument(
        "--report", type=str, metavar="TRACE_DIR",
        help="Generate BENCHMARK.md section from trace",
    )
    parser.add_argument(
        "--diff", type=str, nargs=2, metavar="TRACE_DIR",
        help="Compare two traces side-by-side",
    )
    parser.add_argument(
        "--inject", type=str, choices=[m.value for m in FailureMode],
        help="Inject specific failure mode",
    )
    parser.add_argument(
        "--seed", type=int, default=42,
        help="Random seed for reproducibility (default: 42)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Verbose logging",
    )
    parser.add_argument(
        "--list-tasks", action="store_true",
        help="List available tasks",
    )

    args = parser.parse_args()
    setup_logging(args.verbose)

    if args.list_tasks:
        registry = TaskRegistry()
        tasks = registry.list_tasks()
        table = Table(title="Available Tasks")
        table.add_column("Name", style="bold")
        table.add_column("Features")
        table.add_column("Description")
        for t in tasks:
            table.add_row(t.name, str(t.features_total), t.description)
        console.print(table)
        return

    if args.replay:
        replay_trace(args)
        return

    if args.eval:
        eval_trace(args)
        return

    if args.report:
        generate_report(args)
        return

    if args.diff:
        diff_traces(args)
        return

    if args.compare:
        run_comparison(args)
        return

    if args.baseline:
        run_baseline(args)
        return

    # Default: run full (or dry-run)
    if args.run == "full" or args.dry_run:
        run_full(args)
        return

    # No action specified — show help
    parser.print_help()


if __name__ == "__main__":
    main()
