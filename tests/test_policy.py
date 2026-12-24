"""Rules that every workflow in this repo follows."""

import re

import pytest
from conftest import WORKFLOWS, load

NAMES = sorted(path.name for path in WORKFLOWS.glob("*.yml"))
REUSABLE = [name for name in NAMES if name != "selftest.yml"]


@pytest.mark.parametrize("name", NAMES)
def test_token_is_read_only_and_jobs_have_timeouts(name):
    workflow = load(name)
    assert workflow["permissions"] == {"contents": "read"}
    for job in workflow["jobs"].values():
        assert "permissions" not in job
        assert "uses" in job or job["timeout-minutes"] <= 15


@pytest.mark.parametrize("name", NAMES)
def test_actions_are_pinned_to_a_commit(name):
    text = (WORKFLOWS / name).read_text()
    for reference in re.findall(r"uses:\s*(.+)", text):
        assert reference.startswith("./") or re.fullmatch(
            r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", reference
        )


@pytest.mark.parametrize("name", REUSABLE)
def test_reusable_workflows_only_run_when_called(name):
    workflow = load(name)
    # YAML 1.1 reads the key "on" as True.
    assert list(workflow[True]) == ["workflow_call"]
    assert "secrets" not in workflow[True]["workflow_call"]
    assert "concurrency" not in workflow


@pytest.mark.parametrize("name", NAMES)
def test_scripts_take_values_from_env(name):
    # An expression inside a script lets input text run as shell code.
    for job in load(name)["jobs"].values():
        for step in job.get("steps", []):
            assert "${{" not in step.get("run", "")
