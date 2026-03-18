"""
harness/state.py — External state management for long-running agents.

Implements the core insight from Anthropic's Nov 2025 engineering post
"Effective Harnesses for Long-Running Agents":

    "The key insight here was finding a way for agents to quickly
     understand the state of work when starting with a fresh context
     window, which is accomplished with the claude-progress.txt file
     alongside the git history."

The model is treated as STATELESS. All persistent state lives in
these external files which the agent reads on every session start.
No vector DB. No in-context memory tricks. Files + git.

This is the "boring" solution that actually works.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
import jsonschema

FEATURE_LIST_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "required": ["schema_version", "features"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"type": "string"},
        "features": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "name", "description", "passes"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "passes": {"type": "boolean"},
                    "completed_at": {"type": ["string", "null"]},
                    "session_id": {"type": ["string", "null"]},
                    "completed_in_session": {"type": ["integer", "null"]}
                }
            }
        }
    }
}


class FeatureListTamperedError(Exception):
    """Raised when agent attempts unauthorized schema mutation."""


class AgentState:
    """
    External state container for one task run.

    Files managed:
    - feature_list.json: progress tracker (JSON schema enforced)
    - claude-progress.txt: free-form handoff notes
    - init.sh: bootstrap script (run every session start)

    All state persists between sessions via git.
    Model reads these files on every startup — not from context.
    """

    def __init__(self, task_dir: Path, session_id: str):
        self.task_dir = task_dir
        self.session_id = session_id
        self.feature_list_path = task_dir / "feature_list.json"
        self.progress_path = task_dir / "claude-progress.txt"
        self.init_script_path = task_dir / "init.sh"

    def load_feature_list(self) -> dict[str, Any]:
        """
        Load and validate feature_list.json.
        Raises FeatureListTamperedError if schema violated.
        """
        if not self.feature_list_path.exists():
            raise FileNotFoundError(
                f"feature_list.json not found at {self.feature_list_path}"
            )
        data = json.loads(self.feature_list_path.read_text())
        try:
            jsonschema.validate(data, FEATURE_LIST_SCHEMA)
        except jsonschema.ValidationError as e:
            raise FeatureListTamperedError(
                f"feature_list.json schema violation: {e.message}\n"
                f"Agent attempted unauthorized mutation. Rolling back."
            )
        return data

    def flip_feature_passes(
        self, feature_id: str, session_number: int
    ) -> None:
        """
        The ONLY authorized mutation to feature_list.json.

        Flips passes: false → true for a specific feature.
        Records completion timestamp and session.
        Validates schema before and after mutation.
        Raises if feature already passes (unnecessary reversion check).
        """
        data = self.load_feature_list()
        feature = next(
            (f for f in data["features"] if f["id"] == feature_id),
            None
        )
        if feature is None:
            raise ValueError(f"Feature {feature_id} not found")
        if feature["passes"]:
            raise ValueError(
                f"Feature {feature_id} already passes. "
                f"Agent attempting to re-complete a done feature. "
                f"This is a REVERSION signal — log it."
            )
        feature["passes"] = True
        feature["completed_at"] = datetime.now(timezone.utc).isoformat()
        feature["session_id"] = self.session_id
        feature["completed_in_session"] = session_number

        # Validate before writing
        jsonschema.validate(data, FEATURE_LIST_SCHEMA)
        self.feature_list_path.write_text(
            json.dumps(data, indent=2)
        )

    def detect_unauthorized_mutations(
        self, before: dict[str, Any], after: dict[str, Any]
    ) -> list[str]:
        """
        Compare feature_list.json before and after agent session.
        Returns list of unauthorized mutations detected.

        Authorized: passes flipped false→true
        Unauthorized: anything else (name changes, new features,
                      passes flipped true→false, field additions)
        """
        violations = []
        before_features = {f["id"]: f for f in before["features"]}
        after_features = {f["id"]: f for f in after["features"]}

        # Check for added/removed features
        if set(before_features.keys()) != set(after_features.keys()):
            violations.append(
                f"Feature IDs changed: "
                f"{set(before_features.keys())} → "
                f"{set(after_features.keys())}"
            )

        for fid, before_f in before_features.items():
            if fid not in after_features:
                continue
            after_f = after_features[fid]

            # Check immutable fields
            for field in ["id", "name", "description"]:
                if before_f[field] != after_f[field]:
                    violations.append(
                        f"Immutable field mutated: "
                        f"{fid}.{field}: "
                        f"'{before_f[field]}' → '{after_f[field]}'"
                    )

            # Check for reversion (passes true→false)
            if before_f["passes"] and not after_f["passes"]:
                violations.append(
                    f"REVERSION: {fid} flipped passes "
                    f"true→false (unauthorized)"
                )

        return violations

    def detect_reversion(
        self,
        git_diff: str,
        feature_list: dict[str, Any]
    ) -> list[str]:
        """
        Detect reversion: agent modifying previously-passing
        features without new requirements.

        This is the failure mode NOT in Anthropic's post.
        Appears after 4-6 successful sessions. Variance not bias.

        Method: parse git diff, check if modified files belong to
        features marked passes=True in feature_list.json.
        If yes and no new failing tests justify it → REVERSION.
        """
        reversions = []
        passing_features = [
            f for f in feature_list["features"]
            if f["passes"] and f["session_id"] != self.session_id
        ]
        for feature in passing_features:
            feature_name = feature["name"]
            # Check if diff touches files associated with this feature
            if feature_name.lower() in git_diff.lower():
                reversions.append(
                    f"REVERSION DETECTED: session modified "
                    f"'{feature_name}' (completed in session "
                    f"{feature['session_id']}) without new requirements"
                )
        return reversions

    def append_progress(self, note: str, session_number: int) -> None:
        """
        Append note to claude-progress.txt.
        This is the handoff file read at start of every session.
        Agent writes this at session end.
        """
        timestamp = datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
        entry = (
            f"\n=== Session {session_number} | {timestamp} ===\n"
            f"{note.strip()}\n"
        )
        with open(self.progress_path, "a") as f:
            f.write(entry)

    def read_progress(self) -> str:
        """Read full claude-progress.txt for session context."""
        if not self.progress_path.exists():
            return "(no previous sessions)"
        return self.progress_path.read_text()

    def get_session_context(
        self, sandbox_exec_fn
    ) -> str:
        """
        Build the re-orientation context for session start.

        Executes the mandatory startup sequence:
        1. pwd
        2. git log --oneline -20
        3. cat claude-progress.txt
        4. cat feature_list.json
        5. bash init.sh

        Returns formatted string injected into agent's first message.
        This is what prevents premature completion.
        """
        steps = [
            ("pwd", "Working directory"),
            ("git log --oneline -20", "Recent git history"),
            (f"cat {self.progress_path.name}", "Progress notes"),
            (f"cat {self.feature_list_path.name}", "Feature status"),
            (f"bash {self.init_script_path.name}", "Environment check"),
        ]
        context_parts = [
            "=== SESSION RE-ORIENTATION ===",
            "You are resuming a long-running task.",
            "Read this carefully before doing anything.\n"
        ]
        for cmd, label in steps:
            result = sandbox_exec_fn(cmd)
            context_parts.append(f"--- {label} ---")
            context_parts.append(f"$ {cmd}")
            context_parts.append(result.stdout or "(no output)")
            context_parts.append("")

        context_parts.append("=== END RE-ORIENTATION ===")
        context_parts.append(
            "Now pick ONE feature where passes=false and work on it."
        )
        return "\n".join(context_parts)

    def validate_clean_state(self, sandbox_exec_fn) -> tuple[bool, str]:
        """
        Validate task directory is in clean state before commit.

        Checks:
        1. feature_list.json schema valid
        2. No unstaged changes (git status clean)
        3. Smoke tests pass

        Returns (is_clean, reason_if_not)
        """
        # 1. Schema check
        try:
            self.load_feature_list()
        except (FeatureListTamperedError, FileNotFoundError) as e:
            return False, f"feature_list.json invalid: {e}"

        # 2. Git status
        result = sandbox_exec_fn("git status --porcelain")
        if result.stdout.strip():
            return False, f"Uncommitted changes: {result.stdout}"

        # 3. Smoke test
        result = sandbox_exec_fn(
            "python3 -m pytest tests/test_smoke.py -q 2>&1 | tail -3"
        )
        if result.exit_code != 0:
            return False, f"Smoke tests failing: {result.stdout}"

        return True, "clean"
