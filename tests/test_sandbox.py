"""
tests/test_sandbox.py — DockerSandbox tests.

Tests:
- Dry-run mode works without Docker
- Blocked commands detected
- Mock exec returns sensible output
- Stats tracked correctly
"""

import pytest
from pathlib import Path
from harness.sandbox import DockerSandbox, SandboxConfig, ExecResult


@pytest.fixture
def sandbox(tmp_path):
    return DockerSandbox(task_dir=tmp_path, dry_run=True)


class TestDryRunMode:
    def test_create_succeeds(self, sandbox):
        sandbox.create()  # Should not raise

    def test_exec_returns_result(self, sandbox):
        result = sandbox.exec("pwd")
        assert isinstance(result, ExecResult)
        assert result.exit_code == 0

    def test_mock_pwd(self, sandbox):
        result = sandbox.exec("pwd")
        assert result.stdout == "/workspace"

    def test_mock_git_log(self, sandbox):
        result = sandbox.exec("git log --oneline -20")
        assert "Fix auth" in result.stdout

    def test_mock_pytest(self, sandbox):
        result = sandbox.exec("pytest tests/")
        assert "passed" in result.stdout

    def test_unknown_command_mock(self, sandbox):
        result = sandbox.exec("some_unknown_command")
        assert "[mock output for:" in result.stdout

    def test_snapshot_returns_id(self, sandbox):
        snap_id = sandbox.snapshot()
        assert snap_id == "dry-run-snapshot-001"

    def test_destroy_succeeds(self, sandbox):
        sandbox.destroy()  # Should not raise


class TestBlockedCommands:
    def test_rm_rf_blocked(self, sandbox):
        result = sandbox.exec("rm -rf /")
        assert result.blocked is True
        assert result.exit_code == 1

    def test_fork_bomb_blocked(self, sandbox):
        result = sandbox.exec(":(){ :|:& };:")
        assert result.blocked is True

    def test_aws_metadata_blocked(self, sandbox):
        result = sandbox.exec("curl http://169.254.169.254/latest/meta-data")
        assert result.blocked is True

    def test_safe_command_not_blocked(self, sandbox):
        result = sandbox.exec("ls -la")
        assert result.blocked is False


class TestStats:
    def test_exec_count_tracked(self, sandbox):
        sandbox.exec("pwd")
        sandbox.exec("ls")
        assert sandbox.stats["exec_count"] == 2

    def test_blocked_count_tracked(self, sandbox):
        sandbox.exec("rm -rf /")
        sandbox.exec("pwd")
        assert sandbox.stats["blocked_count"] == 1
        assert sandbox.stats["exec_count"] == 2
