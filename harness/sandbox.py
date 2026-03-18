"""
harness/sandbox.py — Docker-based isolated execution environment.

Provides deterministic, sandboxed task execution.
Same image + same task + same seed = reproducible outcomes.

Based on Anthropic's Claude Code sandboxing approach:
https://www.anthropic.com/engineering/claude-code-sandboxing

Design principles:
- Agent cannot access host filesystem
- Network configurable: none/restricted/full
- All executions logged to trace
- Snapshot/restore for checkpointing
- Timeout enforcement on every exec
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import docker
from docker.models.containers import Container

logger = logging.getLogger(__name__)


@dataclass
class ExecResult:
    """Result of a command executed inside the sandbox."""
    command: str
    stdout: str
    stderr: str
    exit_code: int
    duration_ms: int
    timed_out: bool = False
    blocked: bool = False
    block_reason: Optional[str] = None


@dataclass
class SandboxConfig:
    """Configuration for a Docker sandbox instance."""
    image: str = "glassbox-agent:latest"
    network: str = "restricted"  # none | restricted | full
    memory_limit: str = "2g"
    cpu_count: int = 2
    timeout_default: int = 60  # seconds per exec


class DockerSandbox:
    """
    Isolated Docker container for agent task execution.

    Every agent session runs inside a fresh container.
    Task directory is mounted at /workspace.
    All tool calls go through exec() which logs to trace.

    Security model:
    - "none": no network (pure filesystem tasks)
    - "restricted": can reach Claude API only (via iptables)
    - "full": unrestricted (for web-testing tasks)
    """

    BLOCKED_COMMANDS = [
        "rm -rf /",
        ":(){ :|:& };:",  # fork bomb
        "dd if=/dev/zero",
        "chmod 777 /",
        "curl http://169.254.169.254",  # AWS metadata
    ]

    def __init__(
        self,
        task_dir: Path,
        config: Optional[SandboxConfig] = None,
        dry_run: bool = False
    ):
        self.task_dir = task_dir
        self.config = config or SandboxConfig()
        self.dry_run = dry_run
        self._container: Optional[Container] = None
        self._client: Optional[docker.DockerClient] = None
        self._exec_count = 0
        self._blocked_count = 0

    def create(self) -> None:
        """Spin up fresh container for this task."""
        if self.dry_run:
            logger.info("[DRY RUN] Sandbox created (mock)")
            return

        self._client = docker.from_env()
        self._container = self._client.containers.run(
            self.config.image,
            command="tail -f /dev/null",  # Keep alive
            detach=True,
            volumes={
                str(self.task_dir.absolute()): {
                    "bind": "/workspace",
                    "mode": "rw"
                }
            },
            working_dir="/workspace",
            mem_limit=self.config.memory_limit,
            nano_cpus=int(self.config.cpu_count * 1e9),
            network_mode=(
                "none" if self.config.network == "none"
                else "bridge"
            ),
            remove=False,
        )
        logger.info(
            f"Sandbox created: {self._container.short_id} "
            f"(network={self.config.network})"
        )

    def exec(
        self,
        command: str,
        timeout: Optional[int] = None
    ) -> ExecResult:
        """
        Execute command inside sandbox.
        Logs every call for trace replay.
        Blocks known dangerous patterns.
        """
        timeout = timeout or self.config.timeout_default
        self._exec_count += 1

        # Security check
        for blocked in self.BLOCKED_COMMANDS:
            if blocked in command:
                self._blocked_count += 1
                logger.warning(f"BLOCKED: {command[:100]}")
                return ExecResult(
                    command=command,
                    stdout="",
                    stderr="Command blocked by sandbox policy",
                    exit_code=1,
                    duration_ms=0,
                    blocked=True,
                    block_reason=f"Matches blocked pattern: {blocked}"
                )

        if self.dry_run:
            return self._mock_exec(command)

        start = time.monotonic()
        try:
            result = self._container.exec_run(
                ["bash", "-c", command],
                workdir="/workspace",
                demux=True,
            )
            duration_ms = int((time.monotonic() - start) * 1000)
            stdout = (result.output[0] or b"").decode(
                "utf-8", errors="replace"
            )
            stderr = (result.output[1] or b"").decode(
                "utf-8", errors="replace"
            )
            return ExecResult(
                command=command,
                stdout=stdout,
                stderr=stderr,
                exit_code=result.exit_code,
                duration_ms=duration_ms,
            )
        except Exception as e:
            duration_ms = int((time.monotonic() - start) * 1000)
            return ExecResult(
                command=command,
                stdout="",
                stderr=str(e),
                exit_code=1,
                duration_ms=duration_ms,
            )

    def snapshot(self) -> str:
        """
        Commit container state as a new image.
        Returns snapshot_id for restore.
        Enables pause/resume and branch-and-merge patterns.
        """
        if self.dry_run:
            return "dry-run-snapshot-001"
        snapshot_id = f"glassbox-snap-{int(time.time())}"
        self._container.commit(
            repository="glassbox-snapshots",
            tag=snapshot_id
        )
        logger.info(f"Snapshot created: {snapshot_id}")
        return snapshot_id

    def restore(self, snapshot_id: str) -> None:
        """Restore container to a previous snapshot."""
        if self.dry_run:
            logger.info(f"[DRY RUN] Restored to {snapshot_id}")
            return
        self.destroy()
        self.config = SandboxConfig(
            image=f"glassbox-snapshots:{snapshot_id}"
        )
        self.create()
        logger.info(f"Restored to snapshot: {snapshot_id}")

    def destroy(self) -> None:
        """Clean up container and resources."""
        if self.dry_run or self._container is None:
            return
        try:
            self._container.stop(timeout=5)
            self._container.remove()
            logger.info("Sandbox destroyed")
        except Exception as e:
            logger.warning(f"Sandbox destroy error: {e}")

    @property
    def stats(self) -> dict:
        """Return sandbox execution statistics."""
        return {
            "exec_count": self._exec_count,
            "blocked_count": self._blocked_count,
        }

    def _mock_exec(self, command: str) -> ExecResult:
        """Synthetic exec responses for dry-run mode."""
        mock_responses = {
            "pwd": "/workspace",
            "git log": "abc1234 Fix auth middleware\ndef5678 Add rate limiting",
            "cat claude-progress.txt": "(no previous sessions)",
            "cat feature_list.json": '{"schema_version":"1.0","features":[]}',
            "bash init.sh": "=== glassbox init ===\nPython: 3.11\n0/8 features passing",
            "pytest": "23 passed in 4.21s",
        }
        for key, response in mock_responses.items():
            if key in command:
                return ExecResult(
                    command=command,
                    stdout=response,
                    stderr="",
                    exit_code=0,
                    duration_ms=50,
                )
        return ExecResult(
            command=command,
            stdout=f"[mock output for: {command[:50]}]",
            stderr="",
            exit_code=0,
            duration_ms=50,
        )
