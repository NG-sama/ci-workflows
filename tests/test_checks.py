"""Cases that each check must accept or reject. Bad input is generated here, never committed."""

import json
import random
import shutil
import string

import pytest
from conftest import ROOT

DIGEST = "sha256:" + "0123456789abcdef" * 4


def notebook(outputs=(), count=None):
    cell = {"cell_type": "code", "outputs": list(outputs), "execution_count": count}
    return json.dumps({"cells": [cell], "nbformat": 4})


def compose(image):
    return json.dumps({"services": {"web": {"image": image}}})


# notebook-check


def test_clean_notebook_passes(repo):
    repo.write("a.ipynb", notebook())
    result = repo.run("notebook-check.yml", "check")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (notebook(outputs=[{"output_type": "stream"}]), "1 cell(s) with outputs"),
        (notebook(count=3), "1 cell(s) with an execution count"),
        (
            json.dumps({"worksheets": [{"cells": [{"prompt_number": 1}]}]}),
            "1 cell(s) with an execution count",
        ),
        ("not json", "not a readable notebook"),
        ("[]", "not a readable notebook"),
    ],
)
def test_bad_notebook_is_listed(repo, content, reason):
    repo.write("good.ipynb", notebook())
    repo.write("sub dir/bad.ipynb", content)
    result = repo.run("notebook-check.yml", "check")
    assert result.returncode == 1
    assert f"FAIL 'sub dir/bad.ipynb': {reason}" in result.stdout
    assert "good.ipynb" not in result.stdout


def test_caller_module_cannot_shadow_stdlib(repo):
    repo.write("json.py", "raise SystemExit('shadowed')")
    repo.write("a.ipynb", notebook())
    assert repo.run("notebook-check.yml", "check").returncode == 0


# compose-check


@pytest.fixture(scope="module")
def docker_config(tmp_path_factory):
    return tmp_path_factory.mktemp("docker")


@pytest.fixture
def compose_check(repo, docker_config, monkeypatch):
    # A separate config folder keeps the pinned Compose out of the developer's own setup.
    monkeypatch.setenv("DOCKER_CONFIG", str(docker_config))
    if not (docker_config / "cli-plugins" / "docker-compose").exists():
        repo.install("compose-check.yml")
    return lambda **env: repo.run("compose-check.yml", "check", **env)


@pytest.mark.parametrize(
    "image",
    ["postgres:17", "localhost:5000/team/app:1.2", f"redis@{DIGEST}", f"redis:latest@{DIGEST}"],
)
def test_pinned_image_passes(repo, compose_check, image):
    repo.write("compose.yaml", compose(image))
    result = compose_check()
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("image", "reason"),
    [
        ("postgres", "has no tag"),
        ("localhost:5000/team/app", "has no tag"),
        ("postgres:latest", "uses :latest"),
        ("postgres:${UNSET_TAG:-latest}", "uses :latest"),
        ("postgres:${UNSET_TAG}", "has no tag"),
    ],
)
def test_floating_image_fails(repo, compose_check, image, reason):
    repo.write("docker-compose.yml", compose(image))
    result = compose_check()
    assert result.returncode == 1
    assert reason in result.stdout


def test_local_build_is_exempt(repo, compose_check):
    service = {"build": ".", "image": "app:latest"}
    repo.write("compose.yaml", json.dumps({"services": {"app": service}}))
    assert compose_check().returncode == 0


def test_service_behind_a_profile_is_checked(repo, compose_check):
    service = {"image": "postgres", "profiles": ["debug"]}
    repo.write("compose.yaml", json.dumps({"services": {"db": service}}))
    assert compose_check().returncode == 1


def test_env_file_that_is_not_committed_is_accepted(repo, compose_check):
    service = {"image": "postgres:17", "env_file": ".env"}
    repo.write("compose.yaml", json.dumps({"services": {"db": service}}))
    result = compose_check()
    assert result.returncode == 0, result.stdout


def test_invalid_compose_file_fails(repo, compose_check):
    repo.write("compose.yaml", json.dumps({"services": {"web": {"imagee": "x:1"}}}))
    result = compose_check()
    assert result.returncode == 1
    assert "docker compose config failed" in result.stdout


def test_no_compose_file_fails(compose_check):
    result = compose_check()
    assert result.returncode == 1
    assert "No compose files found" in result.stdout


def test_files_input_merges_and_limits(repo, compose_check):
    repo.write("compose.yaml", json.dumps({"services": {"web": {"image": "web:1"}}}))
    repo.write("compose.prod.yaml", json.dumps({"services": {"web": {"restart": "always"}}}))
    # On its own, compose.prod.yaml has neither an image nor a build.
    assert compose_check().returncode == 1
    merged = compose_check(FILES="compose.yaml:compose.prod.yaml\n")
    assert merged.returncode == 0, merged.stdout


# hygiene: working files


@pytest.mark.parametrize(
    "path",
    [
        ".claude/settings.json",
        ".entire/log",
        ".lavish/plan.html",
        "scratch/a.py",
        "pkg/tmp/a.txt",
        "transcripts/a.md",
        "docs/BUILDREP.md",
        ".env",
        "app/.env.local",
        "data/run.jsonl",
    ],
)
def test_working_file_fails_unless_allowed(repo, path):
    repo.write(path)
    result = repo.run("hygiene.yml", "check")
    assert result.returncode == 1
    assert f"FAIL '{path}'" in result.stdout
    allowed = repo.run("hygiene.yml", "check", ALLOW=f"other\n  ./{path}\n")
    assert allowed.returncode == 0, allowed.stdout


def test_ordinary_files_pass(repo):
    for path in (".env.example", "src/tmpfile.py", "docs/scratch.md", "environment.yml"):
        repo.write(path)
    result = repo.run("hygiene.yml", "check")
    assert result.returncode == 0, result.stdout


def test_allow_matches_whole_segments(repo):
    repo.write("docs/tmp/a.txt")
    assert repo.run("hygiene.yml", "check", ALLOW="docs/tm").returncode == 1
    assert repo.run("hygiene.yml", "check", ALLOW="docs/").returncode == 0


@pytest.mark.parametrize("entry", [".", "./", "/", "/etc", "../x"])
def test_allow_rejects_entries_that_cover_everything(repo, entry):
    result = repo.run("hygiene.yml", "check", ALLOW=entry)
    assert result.returncode == 1
    assert "must be a path inside the repo" in result.stdout


# hygiene: secret scan


@pytest.fixture(scope="module")
def runner_temp(tmp_path_factory):
    return tmp_path_factory.mktemp("runner")


@pytest.fixture
def scan(repo, runner_temp):
    if not (runner_temp / "gitleaks" / "gitleaks").exists():
        repo.install("hygiene.yml", RUNNER_TEMP=str(runner_temp))

    def run(base="", head=""):
        return repo.run(
            "hygiene.yml", "scan", RUNNER_TEMP=str(runner_temp), BASE_SHA=base, HEAD_SHA=head
        )

    return run


def fake_token():
    return "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))


def test_secret_removed_later_in_the_pull_request_is_found(repo, scan):
    token = fake_token()
    base = repo.commit("base")
    repo.write("config.txt", f"token = {token}\n")
    repo.commit("add")
    repo.write("config.txt", "token = none\n")
    head = repo.commit("remove")
    result = scan(base, head)
    assert result.returncode == 1
    assert "github-pat" in result.stdout
    assert token not in result.stdout + result.stderr
    # The same secret is outside the range of a later pull request.
    assert scan(head, repo.commit("later")).returncode == 0


def test_secret_in_checkout_is_found(repo, scan):
    repo.write("config.txt", "token = none\n")
    assert scan().returncode == 0
    repo.write("config.txt", f"token = {fake_token()}\n")
    assert scan().returncode == 1


def test_unknown_commit_fails_instead_of_scanning_nothing(repo, scan):
    head = repo.commit()
    assert scan("0" * 39 + "1", head).returncode != 0


def test_wrong_checksum_stops_the_install(repo, tmp_path):
    result = repo.run(
        "hygiene.yml",
        "install",
        RUNNER_TEMP=str(tmp_path),
        GITLEAKS_VERSION="8.30.1",
        GITLEAKS_SHA256="0" * 64,
    )
    assert result.returncode != 0
    assert not (tmp_path / "gitleaks" / "gitleaks").exists()


# python-ci and node-ci


@pytest.mark.parametrize(
    ("source", "status"),
    [("x = 1\n", 0), ("import os\n", 1), ("x=1\n", 1)],
    ids=["clean", "lint error", "format error"],
)
def test_ruff_step(repo, source, status):
    shutil.copy(ROOT / "fixtures/python/pyproject.toml", repo.path)
    repo.write("a.py", source)
    result = repo.run("python-ci.yml", "ruff", RUFF_VERSION="0.17.8")
    assert result.returncode == status, result.stdout + result.stderr
    assert "ruff 0.17.8" in result.stdout


def test_only_existing_package_scripts_run(repo, tmp_path):
    output = tmp_path / "output"
    repo.write("package.json", json.dumps({"scripts": {"test": "x", "linty": "x"}}))
    result = repo.run("node-ci.yml", "scripts", GITHUB_OUTPUT=str(output))
    assert result.returncode == 0, result.stderr
    assert output.read_text().split() == ["typecheck=false", "lint=false", "test=true"]
