"""
harness/bootstrap.py — Mandatory session re-orientation.

From Anthropic's post: agents prematurely declare "job done" because
they don't orient themselves to current state.

Solution: force the agent to execute these steps before ANY work:
  1. pwd
  2. git log --oneline -20
  3. cat claude-progress.txt
  4. cat feature_list.json
  5. bash init.sh
  6. smoke tests
  7. pick ONE feature

Harness enforces this. Agent cannot skip it.
The agent's first message CONTAINS the output of all these steps.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional
from harness.state import AgentState
from harness.sandbox import DockerSandbox

logger = logging.getLogger(__name__)


@dataclass
class BootstrapResult:
    """Result of mandatory session re-orientation."""
    session_number: int
    context: str           # Full re-orientation text for agent
    next_feature_id: str   # The ONE feature to work on
    next_feature_name: str
    features_done: int
    features_total: int
    environment_healthy: bool
    issues: list[str]


class SessionBootstrap:
    """
    Mandatory startup sequence for every agent session.

    Prevents both named failure modes from Anthropic's post:
    1. One-shotting: agent told to work on EXACTLY ONE feature
    2. Premature completion: agent shown actual current state,
       not what it remembers from context

    The harness enforces this — no way for agent to skip it.
    The context string is injected as the agent's first message.
    """

    FEATURE_SELECTION_RULE = (
        "Pick the FIRST feature where passes=false. "
        "Do not choose which feature to work on. "
        "Work on exactly one feature per session. "
        "Do not touch features where passes=true."
    )

    def run(
        self,
        sandbox: DockerSandbox,
        state: AgentState,
        session_number: int
    ) -> BootstrapResult:
        """
        Execute mandatory re-orientation.
        Returns context string for agent's first message.
        """
        issues = []

        # Step 1-5: Re-orientation via external state files
        context = state.get_session_context(sandbox.exec)

        # Load feature list
        try:
            feature_data = state.load_feature_list()
        except Exception as e:
            issues.append(f"feature_list.json error: {e}")
            feature_data = {"features": []}

        features = feature_data.get("features", [])
        features_done = sum(1 for f in features if f["passes"])
        features_total = len(features)

        # Step 7: Pick exactly ONE feature
        next_feature = self.pick_next_feature(features)
        if next_feature is None:
            # All features complete or no features defined
            return BootstrapResult(
                session_number=session_number,
                context=context,
                next_feature_id="",
                next_feature_name="ALL_COMPLETE",
                features_done=features_done,
                features_total=features_total,
                environment_healthy=len(issues) == 0,
                issues=issues,
            )

        # Step 6: Smoke test
        smoke_result = sandbox.exec(
            "python3 -m pytest tests/test_smoke.py -q 2>&1 | tail -5"
        )
        if smoke_result.exit_code != 0:
            issues.append(
                f"Smoke tests failing: {smoke_result.stdout[:200]}"
            )

        # Build final context with feature assignment
        context += (
            f"\n\n=== YOUR TASK FOR THIS SESSION ===\n"
            f"Feature: {next_feature['name']}\n"
            f"Description: {next_feature['description']}\n"
            f"Progress: {features_done}/{features_total} done\n\n"
            f"RULES (enforced by harness):\n"
            f"1. Work on ONLY this feature\n"
            f"2. Run end-to-end tests before marking passes=true\n"
            f"3. Do NOT modify features where passes=true\n"
            f"4. Commit clean code at session end\n"
            f"5. Update claude-progress.txt before finishing\n"
        )

        return BootstrapResult(
            session_number=session_number,
            context=context,
            next_feature_id=next_feature["id"],
            next_feature_name=next_feature["name"],
            features_done=features_done,
            features_total=features_total,
            environment_healthy=len(issues) == 0,
            issues=issues,
        )

    def pick_next_feature(
        self, features: list[dict]
    ) -> Optional[dict]:
        """
        Returns first feature where passes=False.
        Agent does not choose. Harness decides.
        Enforces incremental one-feature-at-a-time discipline.
        """
        for feature in features:
            if not feature.get("passes", False):
                return feature
        return None  # All complete
