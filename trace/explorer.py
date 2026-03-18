"""
trace/explorer.py — Rich terminal trace viewer.

Replay any agent run step by step.
Every tool call, every decision, every feature state change.
This is what lets Anthropic engineers audit the system.
They don't trust the leaderboard. They replay the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional
from rich.console import Console
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.live import Live
from trace.logger import TraceStep
from trace.replayer import TraceReplayer


class TraceExplorer:
    """
    Rich terminal UI for interactive trace exploration.

    Displays per step:
    - Session number, step number, current feature
    - Tool called and input
    - Tool output (first 10 lines)
    - Feature list status (checkmarks for done)
    - Running token count
    - Any reversion/escalation/sandbox events

    Controls: [n]ext [p]rev [j]ump [q]uit [s]ummary
    """

    def __init__(self, trace_dir: Path):
        self.replayer = TraceReplayer(trace_dir)
        self.console = Console()

    def run_interactive(self) -> None:
        """Launch interactive trace explorer."""
        total = self.replayer.load()
        if total == 0:
            self.console.print("[red]No trace data found.[/red]")
            return

        self.console.print(
            f"[bold]Trace Explorer[/bold] — {total} steps loaded"
        )
        self.console.print(
            "[dim]Controls: [n]ext [p]rev [j]ump <n> "
            "[s]ummary [q]uit[/dim]\n"
        )

        self._render_current_step()

        while True:
            try:
                cmd = input("\n> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break

            if cmd == "q":
                break
            elif cmd == "n":
                self.replayer.next()
                self._render_current_step()
            elif cmd == "p":
                self.replayer.prev()
                self._render_current_step()
            elif cmd.startswith("j"):
                parts = cmd.split()
                if len(parts) == 2 and parts[1].isdigit():
                    self.replayer.jump(int(parts[1]))
                    self._render_current_step()
                else:
                    self.console.print("[red]Usage: j <step_number>[/red]")
            elif cmd == "s":
                self._render_summary()
            else:
                self.console.print(
                    "[dim]Unknown command. "
                    "Use: n, p, j <n>, s, q[/dim]"
                )

    def _render_current_step(self) -> None:
        """Render the current step in Rich format."""
        step = self.replayer.current_step
        if step is None:
            self.console.print("[yellow]No step to display.[/yellow]")
            return

        state = self.replayer.get_state()

        # Header
        header = Table.grid(padding=1)
        header.add_row(
            f"[bold cyan]Session:[/bold cyan] {step.session_id}",
            f"[bold]Step:[/bold] {state.current_step + 1}"
            f"/{state.total_steps}",
            f"[bold]Tokens:[/bold] {state.tokens_so_far:,}",
        )

        # Tool info
        tool_text = Text()
        tool_text.append(f"Tool: ", style="bold")
        tool_text.append(f"{step.tool_called}\n")
        tool_text.append(f"Input: ", style="bold")
        input_str = json.dumps(step.tool_input, indent=2)
        if len(input_str) > 200:
            input_str = input_str[:200] + "..."
        tool_text.append(input_str)

        # Output (first 10 lines)
        output_lines = step.tool_output.split("\n")[:10]
        output_text = "\n".join(output_lines)
        if len(step.tool_output.split("\n")) > 10:
            output_text += f"\n... [{len(step.tool_output.split(chr(10)))} lines total]"

        # Events
        events = []
        if step.reversion_detected:
            events.append("[red bold]REVERSION DETECTED[/red bold]")
        if step.escalation_event:
            events.append("[yellow bold]ESCALATION EVENT[/yellow bold]")
        if step.sandbox_blocked:
            events.append("[red]SANDBOX BLOCKED[/red]")
        if step.compaction_occurred:
            events.append("[blue]COMPACTION[/blue]")
        event_str = " | ".join(events) if events else "[green]OK[/green]"

        # Feature status
        feature_table = self._build_feature_table(step.feature_list_state)

        # Compose panel
        self.console.print(Panel.fit(
            header,
            title=f"[bold]glassbox trace[/bold]",
            border_style="cyan"
        ))
        self.console.print(Panel(tool_text, title="Tool Call"))
        self.console.print(Panel(output_text, title="Output"))
        self.console.print(f"Events: {event_str}")
        if feature_table:
            self.console.print(feature_table)

    def _build_feature_table(self, feature_state: dict) -> Optional[Table]:
        """Build feature status table from state snapshot."""
        if not isinstance(feature_state, dict):
            return None
        features = feature_state.get("features", [])
        if not features:
            return None

        table = Table(title="Feature Status", show_lines=False)
        table.add_column("", width=3)
        table.add_column("Feature")
        table.add_column("Status")

        for f in features:
            if isinstance(f, dict):
                status = f.get("passes", False)
                icon = "[green]v[/green]" if status else "[red]o[/red]"
                name = f.get("name", "unknown")
                status_text = (
                    "[green]PASS[/green]" if status
                    else "[dim]pending[/dim]"
                )
                table.add_row(icon, name, status_text)

        return table

    def _render_summary(self) -> None:
        """Render trace summary."""
        summary = self.replayer.get_summary()

        table = Table(title="Trace Summary")
        table.add_column("Metric", style="bold")
        table.add_column("Value")

        table.add_row("Total Steps", str(summary.get("total_steps", 0)))
        table.add_row("Total Sessions", str(summary.get("total_sessions", 0)))
        table.add_row(
            "Tokens (input)",
            f"{summary.get('total_tokens_input', 0):,}"
        )
        table.add_row(
            "Tokens (output)",
            f"{summary.get('total_tokens_output', 0):,}"
        )
        table.add_row("Reversions", str(summary.get("reversions", 0)))
        table.add_row("Escalations", str(summary.get("escalations", 0)))
        table.add_row("Blocked", str(summary.get("blocked", 0)))
        table.add_row("Compactions", str(summary.get("compactions", 0)))
        table.add_row(
            "Tools Used",
            ", ".join(summary.get("tools_used", []))
        )

        self.console.print(table)

    def show_summary(self, trace_dir: Path) -> None:
        """Non-interactive summary display."""
        self.replayer.load()
        self._render_summary()

    def diff_runs(
        self,
        trace_dir_a: Path,
        trace_dir_b: Path,
    ) -> None:
        """Side-by-side comparison of two runs."""
        replayer_a = TraceReplayer(trace_dir_a)
        replayer_b = TraceReplayer(trace_dir_b)
        replayer_a.load()
        replayer_b.load()

        summary_a = replayer_a.get_summary()
        summary_b = replayer_b.get_summary()

        table = Table(title="Run Comparison")
        table.add_column("Metric", style="bold")
        table.add_column("Run A")
        table.add_column("Run B")
        table.add_column("Delta")

        metrics = [
            ("Total Steps", "total_steps"),
            ("Total Sessions", "total_sessions"),
            ("Tokens (input)", "total_tokens_input"),
            ("Reversions", "reversions"),
            ("Escalations", "escalations"),
            ("Blocked", "blocked"),
            ("Compactions", "compactions"),
        ]

        for label, key in metrics:
            val_a = summary_a.get(key, 0)
            val_b = summary_b.get(key, 0)
            delta = val_b - val_a
            sign = "+" if delta >= 0 else ""
            table.add_row(
                label,
                f"{val_a:,}" if isinstance(val_a, int) else str(val_a),
                f"{val_b:,}" if isinstance(val_b, int) else str(val_b),
                f"{sign}{delta:,}" if isinstance(delta, int) else f"{sign}{delta}",
            )

        self.console.print(table)
