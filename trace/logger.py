"""
trace/logger.py — Complete step-by-step logging for trace replay.

Every agent decision logged. Nothing hidden. This is what makes
the repo "glassbox" — you can see exactly what the agent did and why.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MAX_OUTPUT_SIZE = 10 * 1024  # 10KB truncation limit for tool output


@dataclass
class TraceStep:
    """One atomic step in an agent trace."""
    session_id: str
    step_number: int
    timestamp: str
    tool_called: str
    tool_input: dict
    tool_output: str
    feature_list_state: dict
    tokens_input: int
    tokens_output: int
    compaction_occurred: bool = False
    sandbox_blocked: bool = False
    reversion_detected: bool = False
    escalation_event: bool = False
    duration_ms: int = 0

    def to_json(self) -> str:
        """Serialize to JSON line."""
        data = asdict(self)
        # Truncate large outputs
        if len(data["tool_output"]) > MAX_OUTPUT_SIZE:
            data["tool_output"] = (
                data["tool_output"][:MAX_OUTPUT_SIZE]
                + f"\n... [truncated at {MAX_OUTPUT_SIZE} bytes]"
            )
        return json.dumps(data, default=str)

    @classmethod
    def from_json(cls, line: str) -> TraceStep:
        """Deserialize from JSON line."""
        data = json.loads(line)
        return cls(**data)


@dataclass
class SessionTrace:
    """Metadata for a traced session."""
    session_id: str
    session_number: int
    feature_id: str
    feature_name: str
    started_at: str
    ended_at: Optional[str] = None
    success: Optional[bool] = None
    total_steps: int = 0
    total_tokens_input: int = 0
    total_tokens_output: int = 0


class TraceLogger:
    """
    Append-only JSONL trace logger.

    Every tool call, every decision, every state change.
    JSONL format: one JSON object per line, appendable, streamable.

    Trace directory structure:
      traces/{task_name}/{run_id}/
        steps.jsonl       — all steps across all sessions
        sessions.jsonl    — session-level metadata
        injections.jsonl  — failure injection events
        reversions.jsonl  — reversion detection events
    """

    def __init__(self, trace_dir: Path):
        self.trace_dir = trace_dir
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self._steps_path = trace_dir / "steps.jsonl"
        self._sessions_path = trace_dir / "sessions.jsonl"
        self._injections_path = trace_dir / "injections.jsonl"
        self._reversions_path = trace_dir / "reversions.jsonl"

    def log_step(self, step: TraceStep) -> None:
        """Append one step to the trace."""
        with open(self._steps_path, "a") as f:
            f.write(step.to_json() + "\n")

    def log_session_start(
        self,
        session_id: str,
        session_number: int,
        feature_id: str,
        feature_name: str,
    ) -> None:
        """Log session start metadata."""
        trace = SessionTrace(
            session_id=session_id,
            session_number=session_number,
            feature_id=feature_id,
            feature_name=feature_name,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        with open(self._sessions_path, "a") as f:
            f.write(json.dumps(asdict(trace), default=str) + "\n")

    def log_session_end(
        self,
        session_id: str,
        success: bool,
        total_steps: int,
        tokens_input: int,
        tokens_output: int,
    ) -> None:
        """Log session completion metadata."""
        end_data = {
            "session_id": session_id,
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "success": success,
            "total_steps": total_steps,
            "total_tokens_input": tokens_input,
            "total_tokens_output": tokens_output,
        }
        with open(self._sessions_path, "a") as f:
            f.write(json.dumps(end_data, default=str) + "\n")

    def log_failure_injection(
        self,
        mode: str,
        description: str,
        injected: bool,
    ) -> None:
        """Log a failure injection event."""
        data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "description": description,
            "injected": injected,
        }
        with open(self._injections_path, "a") as f:
            f.write(json.dumps(data) + "\n")

    def log_reversion(
        self,
        session_id: str,
        details: str,
    ) -> None:
        """Log a reversion detection event."""
        data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "session_id": session_id,
            "details": details,
        }
        with open(self._reversions_path, "a") as f:
            f.write(json.dumps(data) + "\n")

    def load_steps(self) -> list[TraceStep]:
        """Load all steps from trace."""
        if not self._steps_path.exists():
            return []
        steps = []
        with open(self._steps_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    steps.append(TraceStep.from_json(line))
        return steps

    def load_sessions(self) -> list[dict]:
        """Load all session metadata from trace."""
        if not self._sessions_path.exists():
            return []
        sessions = []
        with open(self._sessions_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    sessions.append(json.loads(line))
        return sessions

    def step_count(self) -> int:
        """Count total steps without loading all data."""
        if not self._steps_path.exists():
            return 0
        count = 0
        with open(self._steps_path) as f:
            for _ in f:
                count += 1
        return count
