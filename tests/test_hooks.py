"""The hook template must block the same working files as hygiene.yml."""

import re

import pytest
import yaml
from conftest import ROOT

HOOKS = {
    hook.get("alias", hook["id"]): hook
    for repo in yaml.safe_load((ROOT / "templates/.pre-commit-config.yaml").read_text())["repos"]
    for hook in repo["hooks"]
}


@pytest.mark.parametrize(
    ("path", "blocked"),
    [
        (".claude/settings.json", True),
        ("docs/.entire/log", True),
        ("a/transcripts/b.md", True),
        ("BUILDREP.md", True),
        ("x/run.jsonl", True),
        (".env", True),
        ("app/.env.local", True),
        (".env.example.bak", True),
        (".env.example", False),
        ("src/tmpfile.py", False),
        ("docs/scratch.md", False),
        ("environment.yml", False),
    ],
)
def test_working_files_hook_matches_the_hygiene_rule(repo, path, blocked):
    repo.write(path)
    assert (repo.run("hygiene.yml", "check").returncode == 1) is blocked
    assert bool(re.search(HOOKS["working-files"]["files"], path)) is blocked


@pytest.mark.parametrize(
    ("line", "blocked"),
    [
        ("image: redis", True),
        ("image: redis:latest", True),
        ("image: 'localhost:5000/x'", True),
        ("image: redis:7.4 # cache", False),
        ("image: localhost:5000/x:1", False),
        ("image: ghcr.io/a/b@sha256:abc", False),
    ],
)
def test_image_tag_hook(line, blocked):
    assert bool(re.search(HOOKS["image-tags"]["entry"], f"    {line}")) is blocked


@pytest.mark.parametrize("name", ["python-ci", "node-ci", "gitleaks-push", "working-files"])
def test_full_checks_run_before_a_push(name):
    assert "pre-push" in HOOKS[name]["stages"]
