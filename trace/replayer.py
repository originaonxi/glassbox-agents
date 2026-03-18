"""
trace/replayer.py — Deterministic trace replay.

Replays a recorded trace step-by-step.
Same trace = same replay = deterministic audit.

Used for:
- Post-hoc analysis of agent behavior
- Debugging specific failure modes
- Comparing runs at specific decision points
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from trace.logger import TraceLogger, TraceStep


@dataclass
class ReplayState:
    """Current state during replay."""
    current_step: int
    total_steps: int
    current_session: str
    feature_being_worked: str
    tokens_so_far: int
    reversions_so_far: int
    escalations_so_far: int
    blocked_so_far: int


class TraceReplayer:
    """
    Step-through replay of a recorded agent trace.

    Supports forward/backward navigation, jumping to specific
    steps or sessions, and filtering by event type.
    """

    def __init__(self, trace_dir: Path):
        self.logger = TraceLogger(trace_dir)
        self._steps: list[TraceStep] = []
        self._current_index: int = 0
        self._loaded = False

    def load(self) -> int:
        """Load trace data. Returns total step count."""
        self._steps = self.logger.load_steps()
        self._current_index = 0
        self._loaded = True
        return len(self._steps)

    @property
    def total_steps(self) -> int:
        return len(self._steps)

    @property
    def current_step(self) -> Optional[TraceStep]:
        if not self._steps or self._current_index >= len(self._steps):
            return None
        return self._steps[self._current_index]

    def next(self) -> Optional[TraceStep]:
        """Advance to next step."""
        if self._current_index < len(self._steps) - 1:
            self._current_index += 1
        return self.current_step

    def prev(self) -> Optional[TraceStep]:
        """Go to previous step."""
        if self._current_index > 0:
            self._current_index -= 1
        return self.current_step

    def jump(self, step_number: int) -> Optional[TraceStep]:
        """Jump to specific step number."""
        # Find step by step_number field
        for i, step in enumerate(self._steps):
            if step.step_number == step_number:
                self._current_index = i
                return step
        # Fall back to index
        if 0 <= step_number < len(self._steps):
            self._current_index = step_number
            return self.current_step
        return None

    def jump_to_session(self, session_id: str) -> Optional[TraceStep]:
        """Jump to first step of a specific session."""
        for i, step in enumerate(self._steps):
            if step.session_id == session_id:
                self._current_index = i
                return step
        return None

    def get_state(self) -> ReplayState:
        """Get current replay state summary."""
        step = self.current_step
        if step is None:
            return ReplayState(
                current_step=0,
                total_steps=0,
                current_session="",
                feature_being_worked="",
                tokens_so_far=0,
                reversions_so_far=0,
                escalations_so_far=0,
                blocked_so_far=0,
            )

        # Count events up to current position
        steps_so_far = self._steps[:self._current_index + 1]
        return ReplayState(
            current_step=self._current_index,
            total_steps=len(self._steps),
            current_session=step.session_id,
            feature_being_worked=step.feature_list_state.get(
                "current_feature", ""
            ) if isinstance(step.feature_list_state, dict) else "",
            tokens_so_far=sum(s.tokens_input for s in steps_so_far),
            reversions_so_far=sum(
                1 for s in steps_so_far if s.reversion_detected
            ),
            escalations_so_far=sum(
                1 for s in steps_so_far if s.escalation_event
            ),
            blocked_so_far=sum(
                1 for s in steps_so_far if s.sandbox_blocked
            ),
        )

    def filter_events(self, event_type: str) -> list[TraceStep]:
        """Filter steps by event type."""
        filters = {
            "reversion": lambda s: s.reversion_detected,
            "escalation": lambda s: s.escalation_event,
            "blocked": lambda s: s.sandbox_blocked,
            "compaction": lambda s: s.compaction_occurred,
        }
        filt = filters.get(event_type)
        if filt is None:
            return []
        return [s for s in self._steps if filt(s)]

    def get_session_ids(self) -> list[str]:
        """Get unique session IDs in order."""
        seen = []
        for step in self._steps:
            if step.session_id not in seen:
                seen.append(step.session_id)
        return seen

    def get_summary(self) -> dict:
        """Generate trace summary statistics."""
        if not self._steps:
            return {"total_steps": 0}

        sessions = self.get_session_ids()
        return {
            "total_steps": len(self._steps),
            "total_sessions": len(sessions),
            "total_tokens_input": sum(s.tokens_input for s in self._steps),
            "total_tokens_output": sum(s.tokens_output for s in self._steps),
            "reversions": sum(1 for s in self._steps if s.reversion_detected),
            "escalations": sum(1 for s in self._steps if s.escalation_event),
            "blocked": sum(1 for s in self._steps if s.sandbox_blocked),
            "compactions": sum(1 for s in self._steps if s.compaction_occurred),
            "tools_used": list(set(s.tool_called for s in self._steps)),
        }
