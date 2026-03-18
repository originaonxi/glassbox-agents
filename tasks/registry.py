"""
tasks/registry.py — Task registry for glassbox-agents.

Each task is a directory containing:
- feature_list.json: features to implement (JSON schema enforced)
- claude-progress.txt: handoff notes between sessions
- init.sh: bootstrap script
- README.md: task description
- app/: the codebase to work on
- tests/: test suite
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class TaskInfo:
    """Metadata about a registered task."""
    name: str
    path: Path
    description: str
    features_total: int
    has_init_script: bool
    has_tests: bool


class TaskRegistry:
    """
    Registry of available tasks.

    Tasks are discovered by scanning the tasks/ directory.
    Each subdirectory with a feature_list.json is a valid task.
    """

    def __init__(self, tasks_dir: Optional[Path] = None):
        self.tasks_dir = tasks_dir or Path(__file__).parent

    def list_tasks(self) -> list[TaskInfo]:
        """List all registered tasks."""
        tasks = []
        for path in sorted(self.tasks_dir.iterdir()):
            if not path.is_dir():
                continue
            feature_list = path / "feature_list.json"
            if not feature_list.exists():
                continue
            tasks.append(self._load_task_info(path))
        return tasks

    def get_task(self, name: str) -> Optional[TaskInfo]:
        """Get a specific task by name."""
        task_path = self.tasks_dir / name
        if not task_path.is_dir():
            return None
        feature_list = task_path / "feature_list.json"
        if not feature_list.exists():
            return None
        return self._load_task_info(task_path)

    def _load_task_info(self, path: Path) -> TaskInfo:
        """Load task metadata from directory."""
        feature_list = path / "feature_list.json"
        data = json.loads(feature_list.read_text())
        features = data.get("features", [])

        readme = path / "README.md"
        description = ""
        if readme.exists():
            # First non-empty, non-heading line
            for line in readme.read_text().split("\n"):
                line = line.strip()
                if line and not line.startswith("#"):
                    description = line
                    break

        return TaskInfo(
            name=path.name,
            path=path,
            description=description,
            features_total=len(features),
            has_init_script=(path / "init.sh").exists(),
            has_tests=(path / "tests").is_dir() if (path / "tests").exists() else False,
        )
