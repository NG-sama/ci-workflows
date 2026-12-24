"""Run the scripts that ship inside the workflow files, without a copy of them."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


class Repo:
    """A throwaway git repo that plays the caller."""

    def __init__(self, path):
        self.path = path
        self.git("init", "-q")

    def git(self, *args):
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
        return subprocess.run(
            ["git", *identity, *args], cwd=self.path, check=True, capture_output=True, text=True
        ).stdout.strip()

    def write(self, name, text=""):
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git("add", "-f", "--", name)

    def commit(self, message="change"):
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def install(self, workflow, **env):
        """Run the workflow's own install step, with the version and checksum it pins."""
        steps = [s for job in load(workflow)["jobs"].values() for s in job["steps"]]
        pins = next(s["env"] for s in steps if s.get("id") == "install")
        result = self.run(workflow, "install", **pins, **env)
        assert result.returncode == 0, result.stdout + result.stderr

    def run(self, workflow, step_id, **env):
        """Run one workflow step the way Actions runs `shell: bash`."""
        steps = [s for job in load(workflow)["jobs"].values() for s in job["steps"]]
        script = next(s["run"] for s in steps if s.get("id") == step_id)
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            check=False,
            cwd=self.path,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
        )


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "caller"
    path.mkdir()
    return Repo(path)
