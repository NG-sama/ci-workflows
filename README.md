# ci-workflows

Reusable GitHub Actions workflows that my repositories share.

Copied CI files drift. One repo gets a fix, the others keep the old version, and
nobody can say which checks a given repo runs. Here each check exists once. A repo
calls it with a few lines and takes fixes from a version tag.

This is reference code for my own repos. It is small on purpose and has no support
promise. Fork it if you want to depend on it.

## Workflows

All of them run on `ubuntu-24.04` with a read-only token and take no secrets.

| Workflow | What it checks | Inputs (default) |
| --- | --- | --- |
| `python-ci.yml` | `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest` | `python-version` (`3.12`), `working-directory` (`.`), `run-tests` (`true`), `ruff-version` (`0.17.8`) |
| `node-ci.yml` | `pnpm install --frozen-lockfile`, then the `typecheck`, `lint` and `test` scripts that exist | `node-version` (`24`), `working-directory` (`.`) |
| `notebook-check.yml` | Committed notebooks have no outputs and no execution counts | `working-directory` (`.`) |
| `compose-check.yml` | `docker compose config` accepts each file, and each image has a tag other than `latest`, or a digest | `working-directory` (`.`), `files` (all committed compose files), `env-file` (none) |
| `hygiene.yml` | No secrets (gitleaks) and no committed working files | `allow` (none) |

Details that matter when you call them:

- **python-ci**: a project that locks ruff gets its own version through `uv run`.
  `ruff-version` applies only to projects that do not. Only default dependency groups
  are installed. The uv version is the project's `required-version`, or the latest.
- **node-ci**: `package.json` must have a `packageManager` field. It sets the pnpm version.
- **compose-check**: services with `build:` are exempt from the image rule. Services
  behind a profile are checked. If files only work together, join them with a colon
  in `files`: `compose.yaml:compose.prod.yaml`. If a file needs variables, point
  `env-file` at a committed file such as `.env.example`.
- **hygiene**: on a pull request, gitleaks scans every commit between base and head.
  On other events it scans the checked-out files.
- **hygiene**: the working-file check rejects `.claude/`, `.entire/`, `.lavish/`,
  `scratch/`, `tmp/`, `transcripts/`, `BUILDREP.md`, `.env*` and `*.jsonl` at any depth.
  `.env.example` is fine. If a repo ships such a path on purpose, list it in `allow`,
  one path prefix per line.

## How to call one

```yaml
name: ci

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  python:
    uses: NG-sama/ci-workflows/.github/workflows/python-ci.yml@v1
    with:
      python-version: "3.13"

  hygiene:
    uses: NG-sama/ci-workflows/.github/workflows/hygiene.yml@v1
    with:
      allow: |
        examples/transcripts
```

**Concurrency belongs in the caller.** Inside a called workflow, `github.workflow` and
`github.ref` are the caller's values. A group set here would be shared by all jobs of
one run, and they could cancel each other.

[`templates/`](templates) has files to copy: callers for Python, Node and hygiene-only
repos, a Dependabot config, a pull request template and a pre-commit config.

## Run the checks before a push

A failed run in Actions costs minutes and a second push. The
[pre-commit template](templates/.pre-commit-config.yaml) runs the same checks locally.

```sh
cp templates/.pre-commit-config.yaml <your repo>/   # then delete the parts you do not need
uvx pre-commit install                              # once per clone, installs both hooks
```

- **On commit:** lint, format, actionlint, a secret scan of the staged change, and the
  working-files rule from `hygiene.yml`.
- **On push:** the lock check, lint, typecheck and full tests, and a secret scan of
  every commit in the push. A failure stops the push.

Limits:

- Git does not install hooks on clone. CI stays the check that a merge depends on.
- The push hook tests the working tree. Uncommitted changes can change the result.
- The hygiene checks for relative links and transcript content run only in CI.

## Versions

- `v1` is a moving tag. It moves only for compatible fixes: bug fixes, action updates,
  and new inputs whose default keeps the old behavior.
- A change that can fail a repo that passed before gets a new major tag. Examples are a
  stricter rule, a removed input or a new default.
- The tag is created after a change is merged and its selftest is green on `main`.
- If you need a version that cannot move, use a commit SHA instead of `v1`.

## Design decisions

**Check logic is inline in the workflow file.** A called workflow runs against the
caller's checkout, so script files from this repo are not there. The alternative is a
second checkout of this repo at the workflow's own ref. That adds a step that can
resolve to a different version than the one the caller chose. With inline scripts, the
ref in `uses:` covers everything that runs. The cost is longer YAML and no direct import
in tests, so the tests read each script out of the YAML and run it.

**One public repo for everything.** Public and private repos can call it without access
setup, and anyone can read what the checks do. The trade-off is that one bad change to
`v1` reaches every caller at once. The selftest and the versioning rule reduce that
risk. They do not remove it.

## Security

- Third-party actions are pinned to a full commit SHA, with the version in a comment.
  Dependabot proposes updates.
- gitleaks, Docker Compose and actionlint are downloaded as release binaries and checked against a
  SHA-256 in the workflow. Dependabot does not see these. Update them by hand.
- The token has `contents: read`, and checkout does not keep it on disk.
- Inputs reach scripts through environment variables, never through `${{ }}` in a
  script, so an input value cannot run as shell code.
- Do not call these from `pull_request_target`. `python-ci` and `node-ci` run code from
  the pull request.

Known limits:

- A repo's own `.gitleaks.toml` and `.gitleaksignore` apply, so a pull request can
  weaken its own scan. Review changes to those files.
- A secret added only in the conflict resolution of a merge commit is not in the pull
  request scan. The scan of `main` after the merge finds it.
- The working-file check looks at the current files, not at history.

## Tests

`selftest.yml` calls each workflow by local path against [`fixtures/`](fixtures), which
must pass. [`tests/`](tests) covers the cases that must fail. It runs the shipped
scripts in throwaway git repos with bad input made at run time, so no bad file is
committed here. actionlint checks the workflows and the caller templates.

```sh
uv sync --locked
uv run pytest   # needs git, jq and docker on Linux x64; downloads gitleaks and Compose
```

## License

[MIT](LICENSE)
