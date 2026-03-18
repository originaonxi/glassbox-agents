"""
tests/test_state.py — AgentState tests.

Tests:
- Schema validation enforced (valid JSON passes)
- Schema tamper rejected (extra field raises error)
- Only passes flip allowed (name change raises error)
- Reversion detected correctly
- Progress appended correctly
"""

import json
import pytest
from pathlib import Path
from harness.state import AgentState, FeatureListTamperedError


@pytest.fixture
def task_dir(tmp_path):
    """Create a minimal task directory for testing."""
    feature_list = {
        "schema_version": "1.0",
        "features": [
            {
                "id": "feat_1",
                "name": "feature_one",
                "description": "First feature",
                "passes": False,
                "completed_at": None,
                "session_id": None,
                "completed_in_session": None,
            },
            {
                "id": "feat_2",
                "name": "feature_two",
                "description": "Second feature",
                "passes": True,
                "completed_at": "2024-01-01T00:00:00",
                "session_id": "session-001",
                "completed_in_session": 1,
            },
        ],
    }
    (tmp_path / "feature_list.json").write_text(json.dumps(feature_list, indent=2))
    (tmp_path / "claude-progress.txt").write_text("# progress\n")
    (tmp_path / "init.sh").write_text("#!/bin/bash\necho ok\n")
    return tmp_path


@pytest.fixture
def state(task_dir):
    return AgentState(task_dir, session_id="test-session")


class TestSchemaValidation:
    def test_valid_schema_passes(self, state):
        data = state.load_feature_list()
        assert data["schema_version"] == "1.0"
        assert len(data["features"]) == 2

    def test_extra_field_rejected(self, state, task_dir):
        data = json.loads((task_dir / "feature_list.json").read_text())
        data["unauthorized_field"] = "bad"
        (task_dir / "feature_list.json").write_text(json.dumps(data))
        with pytest.raises(FeatureListTamperedError):
            state.load_feature_list()

    def test_extra_feature_field_rejected(self, state, task_dir):
        data = json.loads((task_dir / "feature_list.json").read_text())
        data["features"][0]["extra"] = "bad"
        (task_dir / "feature_list.json").write_text(json.dumps(data))
        with pytest.raises(FeatureListTamperedError):
            state.load_feature_list()

    def test_missing_required_field_rejected(self, state, task_dir):
        data = json.loads((task_dir / "feature_list.json").read_text())
        del data["features"][0]["passes"]
        (task_dir / "feature_list.json").write_text(json.dumps(data))
        with pytest.raises(FeatureListTamperedError):
            state.load_feature_list()


class TestFlipFeature:
    def test_flip_false_to_true(self, state):
        state.flip_feature_passes("feat_1", session_number=1)
        data = state.load_feature_list()
        feat = next(f for f in data["features"] if f["id"] == "feat_1")
        assert feat["passes"] is True
        assert feat["session_id"] == "test-session"
        assert feat["completed_in_session"] == 1

    def test_flip_already_passing_raises(self, state):
        with pytest.raises(ValueError, match="already passes"):
            state.flip_feature_passes("feat_2", session_number=2)

    def test_flip_nonexistent_raises(self, state):
        with pytest.raises(ValueError, match="not found"):
            state.flip_feature_passes("nonexistent", session_number=1)


class TestReversionDetection:
    def test_reversion_detected(self, state):
        feature_list = state.load_feature_list()
        # Simulate git diff touching a passing feature
        git_diff = "app/feature_two.py\napp/other.py\n"
        reversions = state.detect_reversion(git_diff, feature_list)
        assert len(reversions) == 1
        assert "feature_two" in reversions[0]

    def test_no_reversion_for_current_session(self, state):
        feature_list = state.load_feature_list()
        # Change session_id to match current
        for f in feature_list["features"]:
            if f["id"] == "feat_2":
                f["session_id"] = "test-session"
        git_diff = "app/feature_two.py\n"
        reversions = state.detect_reversion(git_diff, feature_list)
        assert len(reversions) == 0

    def test_no_reversion_for_non_passing(self, state):
        feature_list = state.load_feature_list()
        git_diff = "app/feature_one.py\n"
        reversions = state.detect_reversion(git_diff, feature_list)
        assert len(reversions) == 0


class TestUnauthorizedMutations:
    def test_no_mutations_detected(self, state):
        before = state.load_feature_list()
        after = json.loads(json.dumps(before))
        violations = state.detect_unauthorized_mutations(before, after)
        assert violations == []

    def test_name_change_detected(self, state):
        before = state.load_feature_list()
        after = json.loads(json.dumps(before))
        after["features"][0]["name"] = "renamed"
        violations = state.detect_unauthorized_mutations(before, after)
        assert len(violations) == 1
        assert "Immutable field mutated" in violations[0]

    def test_passes_true_to_false_detected(self, state):
        before = state.load_feature_list()
        after = json.loads(json.dumps(before))
        after["features"][1]["passes"] = False
        violations = state.detect_unauthorized_mutations(before, after)
        assert len(violations) == 1
        assert "REVERSION" in violations[0]

    def test_authorized_flip_not_flagged(self, state):
        before = state.load_feature_list()
        after = json.loads(json.dumps(before))
        after["features"][0]["passes"] = True
        violations = state.detect_unauthorized_mutations(before, after)
        assert violations == []


class TestProgress:
    def test_append_progress(self, state, task_dir):
        state.append_progress("Session went well", session_number=1)
        content = (task_dir / "claude-progress.txt").read_text()
        assert "Session 1" in content
        assert "Session went well" in content

    def test_read_progress(self, state):
        result = state.read_progress()
        assert "# progress" in result

    def test_read_progress_no_file(self, tmp_path):
        s = AgentState(tmp_path, "test")
        result = s.read_progress()
        assert "no previous sessions" in result
