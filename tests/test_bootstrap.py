"""
tests/test_bootstrap.py — SessionBootstrap tests.

Tests:
- Picks first passing=false feature
- Returns ALL_COMPLETE when all done
- Context string contains all 5 mandatory sections
"""

import json
import pytest
from pathlib import Path
from harness.state import AgentState
from harness.sandbox import DockerSandbox
from harness.bootstrap import SessionBootstrap, BootstrapResult


@pytest.fixture
def task_dir(tmp_path):
    feature_list = {
        "schema_version": "1.0",
        "features": [
            {
                "id": "feat_1",
                "name": "first_feature",
                "description": "The first feature",
                "passes": True,
                "completed_at": "2024-01-01T00:00:00",
                "session_id": "session-001",
                "completed_in_session": 1,
            },
            {
                "id": "feat_2",
                "name": "second_feature",
                "description": "The second feature",
                "passes": False,
                "completed_at": None,
                "session_id": None,
                "completed_in_session": None,
            },
            {
                "id": "feat_3",
                "name": "third_feature",
                "description": "The third feature",
                "passes": False,
                "completed_at": None,
                "session_id": None,
                "completed_in_session": None,
            },
        ],
    }
    (tmp_path / "feature_list.json").write_text(json.dumps(feature_list, indent=2))
    (tmp_path / "claude-progress.txt").write_text("# progress\n")
    (tmp_path / "init.sh").write_text("#!/bin/bash\necho ok\n")
    # Create tests dir for smoke test
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_smoke.py").write_text("def test_ok(): pass\n")
    return tmp_path


@pytest.fixture
def all_done_dir(tmp_path):
    feature_list = {
        "schema_version": "1.0",
        "features": [
            {
                "id": "feat_1",
                "name": "done_feature",
                "description": "Already done",
                "passes": True,
                "completed_at": "2024-01-01",
                "session_id": "s1",
                "completed_in_session": 1,
            },
        ],
    }
    (tmp_path / "feature_list.json").write_text(json.dumps(feature_list, indent=2))
    (tmp_path / "claude-progress.txt").write_text("")
    (tmp_path / "init.sh").write_text("#!/bin/bash\necho ok\n")
    return tmp_path


class TestFeatureSelection:
    def test_picks_first_failing(self, task_dir):
        bootstrap = SessionBootstrap()
        state = AgentState(task_dir, "test-session")
        sandbox = DockerSandbox(task_dir, dry_run=True)

        result = bootstrap.run(sandbox, state, session_number=1)
        assert result.next_feature_id == "feat_2"
        assert result.next_feature_name == "second_feature"

    def test_skips_passing_features(self, task_dir):
        bootstrap = SessionBootstrap()
        features = json.loads((task_dir / "feature_list.json").read_text())
        result = bootstrap.pick_next_feature(features["features"])
        assert result["id"] == "feat_2"  # First non-passing

    def test_all_complete_when_done(self, all_done_dir):
        bootstrap = SessionBootstrap()
        state = AgentState(all_done_dir, "test-session")
        sandbox = DockerSandbox(all_done_dir, dry_run=True)

        result = bootstrap.run(sandbox, state, session_number=1)
        assert result.next_feature_name == "ALL_COMPLETE"


class TestBootstrapContext:
    def test_context_contains_mandatory_sections(self, task_dir):
        bootstrap = SessionBootstrap()
        state = AgentState(task_dir, "test-session")
        sandbox = DockerSandbox(task_dir, dry_run=True)

        result = bootstrap.run(sandbox, state, session_number=1)
        context = result.context

        # Must contain all 5 re-orientation sections
        assert "Working directory" in context
        assert "Recent git history" in context
        assert "Progress notes" in context
        assert "Feature status" in context
        assert "Environment check" in context

    def test_context_contains_task_assignment(self, task_dir):
        bootstrap = SessionBootstrap()
        state = AgentState(task_dir, "test-session")
        sandbox = DockerSandbox(task_dir, dry_run=True)

        result = bootstrap.run(sandbox, state, session_number=1)
        assert "YOUR TASK FOR THIS SESSION" in result.context
        assert "second_feature" in result.context

    def test_features_count(self, task_dir):
        bootstrap = SessionBootstrap()
        state = AgentState(task_dir, "test-session")
        sandbox = DockerSandbox(task_dir, dry_run=True)

        result = bootstrap.run(sandbox, state, session_number=1)
        assert result.features_done == 1
        assert result.features_total == 3
