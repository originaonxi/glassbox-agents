"""
harness/compactor.py — Context compaction tracker.

Monitors token usage and triggers compaction events when
the agent's context window is approaching limits.

Compaction is when the harness summarizes prior context
and starts a fresh window with the summary + current state files.
This is why external state files matter — they survive compaction.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class CompactionEvent:
    """Record of a context compaction."""
    session_number: int
    step_number: int
    tokens_before: int
    tokens_after: int
    messages_before: int
    messages_after: int
    summary: str


class CompactionTracker:
    """
    Tracks context window usage and triggers compaction.

    The key insight: compaction is not failure. It's expected
    for long-running sessions. What matters is whether the agent
    recovers cleanly after compaction — which requires external state.

    Without external state files, post-compaction agents lose track
    of what they were doing. With them, they re-orient instantly.
    """

    DEFAULT_THRESHOLD = 0.75  # Compact at 75% of max tokens
    DEFAULT_MAX_TOKENS = 200_000

    def __init__(
        self,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        threshold: float = DEFAULT_THRESHOLD,
    ):
        self.max_tokens = max_tokens
        self.threshold = threshold
        self.threshold_tokens = int(max_tokens * threshold)
        self.events: list[CompactionEvent] = []
        self._current_tokens = 0

    def update(self, tokens_used: int) -> bool:
        """
        Update current token count.
        Returns True if compaction should be triggered.
        """
        self._current_tokens = tokens_used
        return tokens_used >= self.threshold_tokens

    def record_compaction(
        self,
        session_number: int,
        step_number: int,
        tokens_before: int,
        tokens_after: int,
        messages_before: int,
        messages_after: int,
        summary: str,
    ) -> CompactionEvent:
        """Record a compaction event for analysis."""
        event = CompactionEvent(
            session_number=session_number,
            step_number=step_number,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            messages_before=messages_before,
            messages_after=messages_after,
            summary=summary,
        )
        self.events.append(event)
        logger.info(
            f"Compaction: {tokens_before} → {tokens_after} tokens "
            f"({messages_before} → {messages_after} messages)"
        )
        return event

    @property
    def total_compactions(self) -> int:
        return len(self.events)

    @property
    def utilization(self) -> float:
        """Current context utilization as fraction."""
        return self._current_tokens / self.max_tokens if self.max_tokens > 0 else 0.0

    def build_compaction_summary(
        self,
        messages: list[dict],
        current_feature: str,
        steps_completed: int,
    ) -> str:
        """
        Build a summary for post-compaction context.

        The summary is minimal — external state files carry the real state.
        This just helps the agent understand what happened before compaction.
        """
        tool_calls = []
        for msg in messages:
            if isinstance(msg.get("content"), list):
                for block in msg["content"]:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tool_calls.append(block.get("name", "unknown"))

        return (
            f"[CONTEXT COMPACTED after {steps_completed} steps]\n"
            f"Working on feature: {current_feature}\n"
            f"Tools used: {', '.join(tool_calls[-10:]) if tool_calls else 'none'}\n"
            f"Re-read claude-progress.txt and feature_list.json to re-orient.\n"
            f"Continue where you left off. Do NOT restart the feature."
        )
