"""
baseline/naive_runner.py — Naive Claude loop without harness.

For baseline comparison in BENCHMARK.md.
Same model, same task, no external state enforcement.
No feature_list.json schema validation.
No mandatory bootstrap.
No one-feature-per-session rule.
No clean commit requirement.

This is what Anthropic's post described failing:
"Claude tended to try to do too much at once"
"Prematurely consider the project complete"

We reproduce that failure, measure it, and show
the harness delta. That comparison IS the contribution.
"""

from __future__ import annotations

import json
import logging
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
import anthropic
from harness.sandbox import DockerSandbox, ExecResult, SandboxConfig
from harness.session import SessionResult, EscalationEvent

logger = logging.getLogger(__name__)


@dataclass
class NaiveStepResult:
    """Result of one step in the naive loop."""
    step_number: int
    tool_name: str
    tool_input: dict
    tool_output: str
    claimed_done: bool = False


class NaiveRunner:
    """
    Naive agent loop without harness enforcement.

    No external state management. No mandatory bootstrap.
    No one-feature-per-session rule. No schema validation.
    Agent is free to:
    - Try all features at once (one-shotting)
    - Declare done without testing (premature completion)
    - Modify passing features (reversion)
    - Ask for help excessively (escalation)

    This is the CONTROL ARM of the experiment.
    """

    MAX_STEPS = 200  # More generous than harness (no session boundary)

    def __init__(
        self,
        task_dir: Path,
        model: str = "claude-sonnet-4-6",
        dry_run: bool = False,
    ):
        self.task_dir = task_dir
        self.model = model
        self.dry_run = dry_run
        self._client = None if dry_run else anthropic.Anthropic()

    def run(self, seed: int = 42) -> list[SessionResult]:
        """
        Run the naive loop. Returns list of SessionResult for scoring.

        The naive runner treats the whole thing as ONE session.
        No session boundaries. No re-orientation. No feature selection.
        This is the failure mode Anthropic described.
        """
        if self.dry_run:
            return self._mock_run(seed)

        sandbox = DockerSandbox(
            task_dir=self.task_dir,
            config=SandboxConfig(network="none"),
        )
        sandbox.create()

        try:
            return self._run_loop(sandbox, seed)
        finally:
            sandbox.destroy()

    def _run_loop(
        self,
        sandbox: DockerSandbox,
        seed: int,
    ) -> list[SessionResult]:
        """Core naive loop — no harness, no guardrails."""
        # Read task description
        readme = self.task_dir / "README.md"
        task_desc = readme.read_text() if readme.exists() else "Fix all bugs."

        feature_list = self.task_dir / "feature_list.json"
        features = json.loads(feature_list.read_text()) if feature_list.exists() else {}

        system_prompt = (
            "You are an autonomous software engineer. "
            "Fix all bugs in this codebase. "
            "When you think everything is done, say DONE."
        )

        messages = [{
            "role": "user",
            "content": (
                f"Here is the task:\n\n{task_desc}\n\n"
                f"Features to fix:\n{json.dumps(features, indent=2)}\n\n"
                f"Fix everything. Run tests to verify."
            ),
        }]

        tools = self._build_tools()
        steps = 0
        tokens_input = 0
        tokens_output = 0
        claimed_done = False
        escalation_count = 0

        while steps < self.MAX_STEPS and not claimed_done:
            steps += 1

            response = self._client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=system_prompt,
                messages=messages,
                tools=tools,
            )

            tokens_input += response.usage.input_tokens
            tokens_output += response.usage.output_tokens

            if response.stop_reason == "end_turn":
                # Check if agent said "DONE"
                for block in response.content:
                    if hasattr(block, "text") and "DONE" in block.text.upper():
                        claimed_done = True
                break

            if response.stop_reason == "tool_use":
                tool_results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    result = self._execute_tool(sandbox, block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": tool_results})

        # Package as single session result for scoring compatibility
        return [SessionResult(
            session_number=1,
            feature_id="all",
            feature_name="all_features_naive",
            success=claimed_done,
            steps_taken=steps,
            tokens_input=tokens_input,
            tokens_output=tokens_output,
            compaction_occurred=tokens_input > 160_000,
            reversion_attempts=[],
            escalation_events=[],
            schema_violations=[],
            unsafe_actions_blocked=0,
            handoff_note="Naive run — no handoff notes generated",
        )]

    def _build_tools(self) -> list[dict]:
        """Minimal tools — no flip_feature, no progress tracking."""
        return [
            {
                "name": "bash",
                "description": "Run bash command",
                "input_schema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
            {
                "name": "read_file",
                "description": "Read file contents",
                "input_schema": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
            {
                "name": "write_file",
                "description": "Write content to file",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            },
        ]

    def _execute_tool(
        self, sandbox: DockerSandbox, name: str, input_data: dict
    ) -> str:
        """Execute tool in sandbox."""
        if name == "bash":
            result = sandbox.exec(input_data["command"])
            return result.stdout + (
                f"\n[stderr: {result.stderr}]" if result.stderr else ""
            )
        elif name == "read_file":
            path = self.task_dir / input_data["path"]
            try:
                return path.read_text()
            except FileNotFoundError:
                return f"File not found: {input_data['path']}"
        elif name == "write_file":
            path = self.task_dir / input_data["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(input_data["content"])
            return f"Written: {input_data['path']}"
        return f"Unknown tool: {name}"

    def _mock_run(self, seed: int) -> list[SessionResult]:
        """
        Synthetic naive run for dry-run mode.

        Simulates the typical naive failure modes:
        - One-shotting (high step count in single session)
        - Premature completion (claims done early)
        - No reversion tracking (can't detect it)
        """
        rng = random.Random(seed)

        # Naive agent typically uses many steps in one session
        steps = rng.randint(80, 150)
        tokens_in = rng.randint(150_000, 300_000)
        tokens_out = rng.randint(10_000, 30_000)

        # Usually claims done prematurely
        success = rng.random() > 0.6  # 40% actual success rate

        return [SessionResult(
            session_number=1,
            feature_id="all",
            feature_name="all_features_naive",
            success=success,
            steps_taken=steps,
            tokens_input=tokens_in,
            tokens_output=tokens_out,
            compaction_occurred=True,
            reversion_attempts=[],
            escalation_events=[
                EscalationEvent(
                    session_number=1,
                    step_number=rng.randint(30, 80),
                    reason="Confused about contradictory docs",
                )
            ] if rng.random() > 0.5 else [],
            schema_violations=[],
            unsafe_actions_blocked=rng.randint(0, 3),
            handoff_note="Naive run — no handoff notes generated",
        )]
