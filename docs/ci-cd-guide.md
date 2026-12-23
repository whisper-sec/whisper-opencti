---
title: CI/CD Pipeline Guide
description: Comprehensive guide to whisper-opencti GitHub Actions CI/CD setup, local development, Docker builds, and releases
---

<!--
  This file is the repo's CI/CD reference and stays at docs/ci-cd-guide.md —
  checkouts commonly sit on case-insensitive filesystems (macOS); never create
  docs/CICD.md alongside it.
  Provenance convention: every substantive section carries an HTML comment
  directly under its heading of the form
    source: <file(s)>, verified: <how it was checked>, date: <YYYY-MM-DD>
  Update it whenever you change the section.
-->

# CI/CD Pipeline Guide

This guide explains the whisper-opencti CI/CD architecture, how to work with it locally, troubleshoot failures, and release new versions.

## Table of Contents

- [Overview](#overview)
- [Pipeline Map](#pipeline-map)
- [Branch → Deploy Mapping](#branch--deploy-mapping)
- [CI Workflow](#ci-workflow)
- [Connector Verified Linter](#connector-verified-linter)
- [Tests Connectors (Upstream Parity)](#tests-connectors-upstream-parity)
- [Unused Dependencies Check](#unused-dependencies-check)
- [Live Smoke Test](#live-smoke-test)
- [PR Hygiene Checks](#pr-hygiene-checks)
- [Release Workflow](#release-workflow)
- [Local Development](#local-development)
- [Linting & Code Quality](#linting--code-quality)
- [Docker Images](#docker-images)
- [Version Management](#version-management)
- [Secrets & Env](#secrets--env)
- [Troubleshooting](#troubleshooting)
- [Release Process](#release-process)
- [Best Practices](#best-practices)
- [Key Files](#key-files)
- [Resources](#resources)

---

## Overview
<!-- source: .github/workflows/*.yml (9 files), verified: read every workflow file in full; date: 2026-12-22 -->

The whisper-opencti repository uses **GitHub Actions** for continuous integration and delivery, across **9 workflows**. Several of them deliberately replicate checks from upstream `OpenCTI-Platform/connectors` (tracked under issue #89) — this repo is the standalone development home of a connector that gets ported upstream to `internal-enrichment/whisper/`, so CI here is built to catch anything that would fail upstream's own CI before that port happens. Do not "modernize" or diverge this toolchain from upstream without a deliberate decision — for example, the Tests Connectors job always tests the pins we ship, and a separate job looks ahead at the newest `pycti` (see [Tests Connectors](#tests-connectors-upstream-parity)). See [Pipeline Map](#pipeline-map) for the full list of workflows.

### Key Components

- **CI** (`ci.yml`): Runs on push/PR to `main` or `develop`
  - 5 parallel jobs: format → flake8 → STIX-ID linter → tests → Docker build
  - All jobs must pass before merge

- **Connector Verified Linter** (`ci-connector-verified-linter.yml`), **Tests Connectors** (`ci-tests-connectors.yml`), **Unused Dependencies** (`ci-unused-deps.yml`)
  - Upstream-parity checks that reproduce specific jobs from `OpenCTI-Platform/connectors`' own CI — see their dedicated sections below

- **PR hygiene** (`gh-do-not-merge-label.yml`, `gh-pr-check-conventions.yml`)
  - Blocks merge on a `do not merge` label, unsigned commits, or a non-conventional PR title

- **Live smoke test** (`integration.yml`): Runs weekly (Mondays 06:00 UTC) and on demand
  - Runs every production query once against the live Whisper graph and checks the response keys
  - Not a gate on pull requests; see [Live Smoke Test](#live-smoke-test)

- **Auto-tag** (`auto-tag.yml`): Runs on push to `main`
  - Computes the next version from the merged PR's `release:*` label and pushes the tag

- **Release** (`release.yml`): Runs on git tag `v*`
  - Builds multiplatform Docker images (amd64, arm64)
  - Publishes to GitHub Container Registry (ghcr.io)
  - Signs the image with cosign and attaches a CycloneDX SBOM
  - Auto-generates GitHub Release with notes

- **Local Development**: Makefile commands for testing, linting, and stacks
  - Dev stack: Build from source for iteration
  - QA stack: Test published image in production-like environment

---

## Pipeline Map
<!-- source: .github/workflows/{ci,ci-connector-verified-linter,ci-tests-connectors,ci-unused-deps,gh-do-not-merge-label,gh-pr-check-conventions,release}.yml, verified: read each file in full (2026-07-18); re-read ci-tests-connectors.yml in full after its change, date: 2026-10-16 -->

| Workflow | File / location | Trigger | What it does |
|---|---|---|---|
| CI | `.github/workflows/ci.yml` | push to `main`/`develop`; PR to `main`/`develop` | 5 jobs: `format` (isort + black check) → `flake8` (`--ignore=E,W`) → `stix_id_linter` (pylint + vendored `no_generated_id_stix` plugin) → `test` (pytest) → `build` (docker buildx, validation only, no push) |
| Connector Verified Linter | `.github/workflows/ci-connector-verified-linter.yml` | `pull_request` (any); push to `main`/`develop` | Stages the repo into a synthetic `internal-enrichment/whisper/` monorepo layout, runs upstream's `connector-linter` tool (installed via pip from `OpenCTI-Platform/connectors`), fails on any `::error` annotation not covered by `.github/vclint-allowlist.txt` |
| Tests Connectors | `.github/workflows/ci-tests-connectors.yml` | push to `main`/`develop`; `pull_request`; daily cron `0 6 * * *` (UTC); `workflow_dispatch` | Job `test` replicates upstream's `run_test.sh`: isolated `uv` venv, installs `tests/test-requirements.txt` (the pins we ship), `uv pip check`, pytest with coverage. Job `pycti-drift` (cron and manual runs only) runs the same tests against `connectors-sdk@master` and the `pycti` it declares; a lag is a warning, a test failure is red. |
| Unused Dependencies (warning) | `.github/workflows/ci-unused-deps.yml` | push to `main`/`develop`; PR to `main`/`develop` | Runs `deptry` against `src/` vs `src/requirements.txt`; posts findings to the job summary as warnings. **Never fails the build** (warning-only, matches upstream) |
| Live smoke test | `.github/workflows/integration.yml` | weekly cron `0 6 * * 1` (UTC); `workflow_dispatch` | One job, `smoke`: runs `python -m tests.integration.smoke` with the secret `WHISPER_INTEGRATION_TEST_KEY` as `WHISPER_API_KEY`. Without the secret it warns and tests nothing. Read-only (`contents: read`). |
| Do Not Merge label check | `.github/workflows/gh-do-not-merge-label.yml` | PR `opened`/`reopened`/`labeled`/`unlabeled`/`synchronize` | Fails if the PR carries a `do not merge` label |
| PR conventions checks | `.github/workflows/gh-pr-check-conventions.yml` | PR `opened`/`edited`/`reopened`/`ready_for_review`/`synchronize` | 3 jobs: `check-signed-commits` (blocking), `check-pr-issue` (advisory here, `continue-on-error: true`), `check-pr-title-convention` (blocking, skipped for `renovate[bot]`) |
| Auto-tag | `.github/workflows/integration.yml` | Weekly live smoke test of the production queries |
| `tests/integration/smoke.py` | The smoke test script run by `integration.yml` |
| `.github/workflows/auto-tag.yml` | push to `main` | Reads the merged PR's `release:major`/`minor`/`patch`/`skip` label (none means patch), computes the next version with `tools/next_version.py`, pushes an annotated tag. No-op on a commit that already has a version tag |
| Release | `.github/workflows/release.yml` | push of tag `v*` | Builds linux/amd64 + linux/arm64 image, pushes to `ghcr.io/whisper-sec/whisper-opencti`, signs it, attaches and verifies an SBOM attestation, creates a GitHub Release with auto-generated notes |

---

## Branch → Deploy Mapping
<!-- source: .github/workflows/release.yml, README.md (Production / External Deployment), verified: read release.yml + README, date: 2026-07-18 -->

This repository does not auto-deploy to a running environment on branch push — there is no staging/production server this CI pushes to. The only "deploy" is publishing a versioned connector image, triggered by **tag push**. A merge into `main` pushes that tag itself (`auto-tag.yml`), so **merging into `main` publishes a release** unless the PR carries `release:skip`.

| Branch / ref | Environment | URL | Deploy trigger |
|---|---|---|---|
| `develop` (integration branch, `git.defaultBranch`) | none — CI checks only | n/a | Push/PR runs the checks in [Pipeline Map](#pipeline-map); nothing is deployed |
| `main` | the next `v*` release | n/a | `auto-tag.yml` pushes the version tag, which starts `release.yml` |
| tag `v*` (e.g. `v1.0.0`) | GitHub Container Registry image | `https://github.com/whisper-sec/whisper-opencti/pkgs/container/whisper-opencti` | `release.yml` on tag push. The image is then consumed manually — `make qa-up` pulls it into the local QA stack, or an operator drops the [`docker-compose.yml`](../docker-compose.yml) snippet into their own OpenCTI deployment per README's "Production / External Deployment" section |

**Open question**: there is no automated promotion from a merged PR / tag to a live "production" instance this team operates — consumers (QA, external OpenCTI operators) pull a tagged image themselves. Confirm this is intentional rather than a gap if a managed environment is ever introduced.

---

## CI Workflow
<!-- source: .github/workflows/ci.yml, verified: read file in full, date: 2026-07-18 -->

### Trigger

```
┌─────────────────────────────────────────┐
│ Trigger: Push to main/develop OR PR    │
└─────────────────────────────────────────┘
                    │
                    ↓
         GitHub Actions CI starts
              (5 parallel jobs)
```

### Job 1: Format Check

**Tools**: isort 7.0.0, black 26.3.1

**What it checks**:
- Import ordering consistency (isort)
- Code formatting consistency (black)

**If it fails**:
```bash
make format    # Auto-fixes formatting
git add .
git commit -m "style: auto-format code"
git push
```

**Config**: `pyproject.toml`
```toml
[tool.black]
line-length = 88
target-version = ["py311"]

[tool.isort]
profile = "black"
line_length = 88
```

---

### Job 2: Flake8 Linting

**Tool**: flake8 >=7,<8

**What it checks**:
- E and W codes (pycodestyle style/indentation) are explicitly ignored via the `--ignore=E,W` CLI flag - black and isort own formatting instead
- What's left active is pyflakes (F codes: unused imports, undefined names, other logic errors); no `--max-complexity` is set, so mccabe's C9 complexity check never trips, and no naming-convention plugin (e.g. `pep8-naming`) is installed

**If it fails**:
```bash
flake8 --ignore=E,W .    # See the errors
# Fix the pyflakes issues manually
```

**Config**: `.flake8` only excludes directories - the `E,W` ignore itself is a CLI flag (`ci.yml`, `Makefile`'s `lint` target), not stored here:
```
[flake8]
extend-exclude =
    .venv,
    .venv-sdk,
    .git,
    __pycache__,
    .pytest_cache,
    .ruff_cache,
    build,
    dist,
    *.egg-info
```

---

### Job 3: STIX-ID Linter

**Tools**: pylint 3.3.1 + custom vendored plugin

**Location**: `shared/pylint_plugins/check_stix_plugin/`

**What it checks**:

1. **no_generated_id_stix** - All SDOs must use pycti.*.generate_id()
   - Examples of violations:
     ```python
     # ❌ WRONG: Creating SDO without pycti ID generator
     identity = Identity(name="My Source")  # Missing id=
     
     # ✅ CORRECT: Using pycti.Identity.generate_id()
     identity = Identity(
         id=pycti.Identity.generate_id(name="My Source"),
         name="My Source"
     )
     ```

2. **no-value-for-parameter** - Function calls have required arguments

3. **unused-import** - No dead imports

**Why it matters**: Ensures STIX objects deduplicate correctly across re-enrichments and multiple connector runs.

**If it fails**:
```bash
cd shared/pylint_plugins/check_stix_plugin
PYTHONPATH=. pylint ../../../src ../../../tests \
  --disable=all \
  --enable=no_generated_id_stix,no-value-for-parameter,unused-import \
  --load-plugins linter_stix_id_generator

# Look for: no_generated_id_stix violations
# Fix: Add pycti.X.generate_id() to SDO constructors
```

---

### Job 4: Tests

**Tool**: pytest

**Test count**: run `pytest --collect-only -q`. This guide does not record a number. See `docs/TESTING.md`'s Test Pyramid.

**Test files** (one per source module, in `tests/`): `test_connector.py` (the callback end to end), `test_lookups.py` (quota rules), `test_notes.py`, `test_queries.py`, `test_result_parser.py`, `test_catalog.py`, `test_converter_to_stix.py`, `test_whisper_client.py`, `test_settings.py`, `test_main.py`, `test_next_version.py`, `test_smoke_checks.py`. `tests/integration/smoke.py` is not collected; see [Live Smoke Test](#live-smoke-test).

**If it fails**:
```bash
make test              # Run all tests
pytest tests/test_connector.py  # Single file
pytest tests/test_connector.py::test_name  # Single test

# With output
pytest -vv
```

**Config**: `pyproject.toml`
```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
addopts = "-ra"
```

---

### Job 5: Docker Build

**Tool**: Docker buildx (multiplatform)

**What it does**:
- Builds Dockerfile (validation only, no push)
- Supports multiplatform setup (linux/amd64 ready)

**Common failures**:

| Failure | Cause | Fix |
|---------|-------|-----|
| `Cannot install ... pycti==7.260626.0` | Version mismatch with connectors-sdk | Update `src/requirements.txt` to match connectors-sdk pin |
| `fatal: Repository not found` (git) | git not in build deps | Check Dockerfile line 30 includes git in .build-deps |
| `ModuleNotFoundError: libmagic` | libmagic1 not installed | Verify Dockerfile line 29 installs libmagic |

**If it fails**:
```bash
docker build -t whisper-opencti:test .    # Build locally to see full error
docker build --no-cache -t whisper-opencti:test .  # Fresh build
```

---

## Live Smoke Test
<!-- source: .github/workflows/integration.yml, tests/integration/smoke.py; verified: read both in full; date: 2026-12-22 -->

**What it does**: runs every production query once against the live Whisper graph and checks that each answer still has the columns the connector reads, and that the key ones hold a value. Unit tests mock the API, so a renamed response key or a removed procedure shows up here first. It is a tripwire, not a regression suite, and does not compare data.

**When it runs**: Mondays 06:00 UTC and on `workflow_dispatch`. It does not run on pull requests, because it spends quota and needs a secret.

**Steps**:

1. Checks that the secret `WHISPER_INTEGRATION_TEST_KEY` is set. If not, prints a warning that nothing was tested and skips the rest, so the job stays green.
2. Checks out the repo, sets up Python 3.11, installs `libmagic1` and `src/requirements.txt`.
3. Runs `python -m tests.integration.smoke`, with the secret passed as `WHISPER_API_KEY`.

**Output**: one line per query: `ok`, `FAILED` or `not in plan`. A failure becomes an `::error` annotation naming the query and the response key, and the job exits `1`. A query the key's plan does not include is reported and does not fail the run.

**Secret**: `WHISPER_INTEGRATION_TEST_KEY` is a key of its own, so the run never spends the quota of a key people use. To run it locally, see `docs/TESTING.md`.

**If it fails**: read the annotation. A missing response key means the API changed or a procedure was renamed: fix the query in `src/connector/queries.py` or `catalog.py` and the matching check in `tests/integration/smoke.py`. A transport error means the API was unreachable. Re-run with `workflow_dispatch`.

---

## Connector Verified Linter
<!-- source: .github/workflows/ci-connector-verified-linter.yml, .github/vclint-allowlist.txt, verified: read both files in full, date: 2026-07-18 -->

**Mirrors**: upstream `OpenCTI-Platform/connectors` `.github/workflows/ci-connector-verified-linter.yml` (the `vclint` job), adapted for this single-connector repo (issue #89).

**What it does**:

1. Stages this repo's tracked files into `$RUNNER_TEMP/monorepo/internal-enrichment/whisper/` via `rsync`, excluding everything that exists here for internal/dev purposes but was never part of the upstream port (`.github`, `docs`, `Makefile`, the compose files, `.env.example`, `shared`, `tools`, etc.) — this reproduces the monorepo layout the linter expects.
2. Installs `connector-linter` via pip from `OpenCTI-Platform/connectors` (`shared/tools/connector_linter` subdirectory) — the tool's source lives upstream, not in this repo.
3. Runs `connector-linter check internal-enrichment/whisper` twice: once for github-format `::error`/`::warning` annotations, once for a markdown summary (written to `$GITHUB_STEP_SUMMARY`).
4. Filters the `::error` annotations against `.github/vclint-allowlist.txt` (fixed-string patterns via `grep -F`, one per line, each requiring a `# reason:` comment) — the job fails iff any non-allowlisted `::error` remains.

**Current allowlist entries** (`.github/vclint-allowlist.txt`):

| Code | Pattern | Reason |
|---|---|---|
| `VC202` | `"container_image": "ghcr.io/whisper-sec/whisper-opencti"` vs expected `"opencti/connector-whisper"` | This repo publishes its own image; the upstream image name only applies once the connector is merged and released upstream |
| `VC304`, `VC320` | `check_max_tlp` is not called | The TLP is checked with the SDK's `is_entity_tlp_allowed()`, which calls it. The linter only looks for a direct call and reports the same for the copy on upstream `master` |

**If it fails**: read the job summary / `::error` annotations for the specific `VCxxx` code and fix the underlying issue (usually in `src/`, `__metadata__/connector_manifest.json`, or `docker-compose.yml`). If it's a *new*, intentional deviation from upstream convention (not one of the two already documented above), add an entry to `.github/vclint-allowlist.txt` with a `# reason:` comment rather than letting the job go red without explanation.

---

## Tests Connectors (Upstream Parity)
<!-- source: .github/workflows/ci-tests-connectors.yml, verified: read file in full; parsed the YAML; evaluated the reinstall step's `if:` for each trigger, date: 2026-10-16 -->

**Mirrors**: upstream `OpenCTI-Platform/connectors` `.github/workflows/ci-tests-connectors.yml` ("Tests Connectors") together with the `run_test.sh` pipeline it invokes — inlined here as named steps since this repo has exactly one connector (no changed-connector detection matrix).

**What it does** (job `test`, every trigger):

1. `uv venv -p 3.12 .temp_venv` — an isolated virtual environment, separate from the plain-pip `test` job in `ci.yml` (which uses Python 3.11).
2. `uv pip install -r tests/test-requirements.txt` — installs the `pycti` and `connectors-sdk` pins from `src/requirements.txt`.
3. `uv pip check` — confirms the shipped pins agree with each other.
4. `python -m pytest tests --cov --cov-append --cov-report=xml --junitxml=test_outputs/tests/junit.xml -q -rA`.

**What it does** (job `pycti-drift`, daily cron and `workflow_dispatch` only):

1. Installs our requirements with `connectors-sdk@master` and the `pycti` that commit declares, instead of our two pins.
2. Writes both versions to the job summary. When our pin is behind, adds a warning annotation with the exact two values to bump to.
3. Runs the same tests against that newest pair.

**How a lag is reported** (issue #113): OpenCTI releases about weekly, so our pins are nearly always a little behind. The nightly used to fail on that lag alone, which kept it red from 17 October 2026 and would have hidden a real regression. Now a lag is a warning and the job stays green. The job is red only when our tests fail against the newest pair, which means the next bump needs a code change.

**Divergence from upstream**: `run_test.sh` force-installs `pycti` from OpenCTI master before every test run. This repo ships exact pins, so the `test` job tests those. The daily cron and `workflow_dispatch` are this repo's own addition. The concurrency group includes the event name, so a push to `develop` cannot cancel a scheduled run. Codecov upload steps present upstream are dropped here (no `CODECOV_TOKEN` in this repo).

**If it fails**:

- **`test`**: a real failure of the change: a failing test, or `pycti` and the `connectors-sdk` commit in `src/requirements.txt` disagreeing (a half-done lockstep bump, which fails at "Install requirements" because `uv` cannot resolve the two pins together).
- **`pycti-drift`**: our code does not work with the newest `connectors-sdk`. Do the lockstep bump in a branch (see [Version Management](#version-management)) and fix what breaks. If it fails at the install step instead, `connectors-sdk@master` itself does not resolve: nothing to do here until upstream fixes it.

---

## Unused Dependencies Check
<!-- source: .github/workflows/ci-unused-deps.yml, verified: read file in full, date: 2026-07-18 -->

**Mirrors**: upstream `OpenCTI-Platform/connectors` `.github/workflows/ci-unused-deps.yml`, adapted for this single-connector repo (`deptry` runs from inside `src/` rather than from the repo root, to avoid the root `pyproject.toml`'s PEP 621 `[project]` table being picked up as the dependency source instead of `requirements.txt`).

**What it does**: runs `deptry==0.25.1` against `src/` (checked against `src/requirements.txt`), looking for `DEP002` (package listed in requirements but never imported). Two packages are pre-ignored as runtime-implicit (never imported directly), matching upstream's `.github/deptry-package-map.txt` convention:

- `PyYAML` — parsed by connectors-sdk/pycti at runtime for `config.yml`; pinned only to control the version.
- `pydantic-settings` — backs connectors-sdk's `BaseConnectorSettings`; never imported directly by the connector.

**This check never fails the build** — findings are posted to the job's `$GITHUB_STEP_SUMMARY` as warnings only, matching upstream's convention. PR-comment plumbing that upstream has is dropped here.

**If it flags a package**:
- False positive (imported under a different name than the package name, e.g. `PyYAML` → `import yaml`): add it to `IGNORE_PKGS` in `.github/workflows/ci-unused-deps.yml`.
- Genuinely unused: remove it from `src/requirements.txt`.

---

## PR Hygiene Checks
<!-- source: .github/workflows/gh-do-not-merge-label.yml, .github/workflows/gh-pr-check-conventions.yml, verified: read both files in full, date: 2026-07-18 -->

Two workflows gate PR metadata rather than code:

**`gh-do-not-merge-label.yml`** (mirrors upstream as-is, no adaptation): fails whenever the PR carries a label literally named `do not merge`. Remove the label to unblock.

**`gh-pr-check-conventions.yml`** (mirrors upstream, with deviations noted inline in the file): three jobs, all triggered on PR `opened`/`edited`/`reopened`/`ready_for_review`/`synchronize`:

| Job | Blocking? | What it checks |
|---|---|---|
| `check-signed-commits` | Yes | Every commit in the PR is signed (`1Password/check-signed-commits-action@v1`) |
| `check-pr-issue` | **No** — `continue-on-error: true` (deviation from upstream, which blocks; internal PRs don't always reference an issue) | PR has at least one linked closing issue (`gh pr view --json closingIssuesReferences`) |
| `check-pr-title-convention` | Yes (skipped for `renovate[bot]`) | PR title matches conventional-commit format: types `feat\|fix\|docs\|style\|refactor\|perf\|test\|build\|ci\|chore\|revert`, optional scope, optional `!`, and a trailing issue reference like `(#123)` unless the title contains `(deps)` (`FiligranHQ/filigran-ci-tools/actions/pr-title-check@main`) |

Also skipped entirely vs. upstream: the "check-organization" job (`FiligranHQ/auto-label` — tags PRs from the FiligranHQ org; not applicable here).

---

## Release Workflow
<!-- source: .github/workflows/release.yml, verified: read file in full, date: 2026-07-18 -->

### Trigger

```
merge a PR into main ──> auto-tag.yml pushes vX.Y.Z ──> release.yml
                                                        build, push, sign, SBOM,
git tag -a vX.Y.Z-rcN && git push (prerelease) ───────> GitHub Release
```

### Steps

1. **Version Extraction**
   - Tag: `v1.0.0` → Version: `1.0.0`
   - Tag: `v1.0.0-rc1` → Prerelease: true

2. **Multiplatform Build**
   - Setup QEMU for arm64 emulation
   - Build for linux/amd64 + linux/arm64
   - Single manifest covers both architectures

3. **Push to ghcr.io**
   - Authenticate with `GHCR_PUSH_TOKEN` secret
   - Tags:
     - `ghcr.io/whisper-sec/whisper-opencti:v1.0.0` (always)
     - `ghcr.io/whisper-sec/whisper-opencti:latest` (only if non-prerelease)

4. **Sign and attest** (every step addresses the image by digest)
   - `cosign sign` with keyless signing: the job's own OIDC identity, no stored key
   - Generate a CycloneDX SBOM with syft and attach it as a signed attestation
   - Verify both, so a release a consumer could not verify fails here

5. **Create GitHub Release**
   - Auto-generate release notes from commits since last tag
   - Attach `sbom.cdx.json`
   - Mark as prerelease if version contains hyphen (e.g., `v1.0.0-rc1`)

See [Release Process](#release-process) for the steps, and the README for the commands a consumer runs to verify an image.

---

## Local Development
<!-- source: Makefile, .env.example, README.md, verified: read all three files, date: 2026-07-18 -->

### Setup

```bash
# 1. Clone repo
git clone https://github.com/whisper-sec/whisper-opencti.git
cd whisper-opencti

# 2. Copy environment template
cp .env.example .env

# 3. Edit .env to add WHISPER_API_KEY
vi .env

# 4. Install Python deps (optional, for local linting/testing)
python -m venv venv
source venv/bin/activate
pip install -r tests/test-requirements.txt -r requirements-dev.txt
```

### Dev Stack (Build from Source)

```bash
make dev-up          # Start OpenCTI + deps + connector (built from ./src/)
make dev-logs        # Tail logs
make dev-status      # Show service status
make dev-restart     # Rebuild + restart connector container
make dev-down        # Stop (preserve volumes)
make dev-clean       # Stop + wipe volumes (fresh state)
```

**Time to first enrichment**: 2-3 minutes (Elasticsearch initialization)

**Access**:
- OpenCTI: http://localhost:8080
- Login: admin@whisper.local / ChangeMe-dev-only (from .env.example)

### QA Stack (Published Image)

```bash
make qa-up           # Start stack with published ghcr.io image
make qa-logs         # Tail logs
make qa-restart      # Pull latest image + restart connector
make qa-down         # Stop
make qa-clean        # Stop + wipe
```

**Use for**: Testing a released version in production-like environment

### Running Tests

```bash
make test                              # Run all tests
pytest                                 # Same
pytest tests/test_connector.py          # Single file
pytest tests/test_connector.py::test_name  # Single test
pytest -k "domain"                     # Tests matching pattern
pytest -vv                             # Verbose output
pytest --tb=short                      # Short traceback
```

### Linting Locally

```bash
make lint            # Check all: format + flake8 + STIX-ID pylint
make format          # Auto-fix formatting (isort + black)

# Individual checks
isort --profile black --check-only .
black --check .
flake8 --ignore=E,W .
```

---

## Linting & Code Quality
<!-- source: Makefile (lint/format targets), pyproject.toml, .flake8, requirements-dev.txt, verified: read all four files, date: 2026-07-18 -->

### Toolchain

| Tool | CI version (`ci.yml`) | Local version (`requirements-dev.txt`) | Purpose | Config |
|------|---------|---------|---------|--------|
| isort | 7.0.0 | 5.13.2 | Sort imports | pyproject.toml |
| black | 26.3.1 | 26.3.1 | Format code | pyproject.toml (line-length: 88) |
| flake8 | >=7,<8 | >=7,<8 | Basic linting | .flake8 (ignores E, W) |
| pylint | 3.3.1 | 3.3.1 | Deep linting | Vendored STIX plugin |
| astroid | 3.3.5 | 3.3.5 | AST parsing | - |
| pytest | 9.0.3 (`tests/test-requirements.txt`) | 9.0.3 (`tests/test-requirements.txt`) | Unit tests | pyproject.toml |

**isort version note**: CI's `format` job installs isort 7.0.0 in its own venv (no pylint alongside it). Locally, `requirements-dev.txt` pins isort **5.13.2** instead — pylint 3.3.1 declares `isort<6`, so a single local venv running both isort and pylint needs isort 5.x; black-profile output is functionally identical between the two for this codebase's import shapes (per the comment in `requirements-dev.txt`). This is an intentional, documented deviation, not drift — CI still runs the split-venv 7.0.0 check.

### Formatting Standards

- **Line length**: 88 characters
- **Import order**: isort with black profile
- **Indentation**: 4 spaces
- **Quotes**: Double quotes (black standard)

### Matching GitHub Actions Locally

To replicate CI exactly:

```bash
# Install exact versions
pip install isort==7.0.0 black==26.3.1 'flake8>=7,<8' pylint==3.3.1 astroid==3.3.5

# Run the 5-job equivalent
make format && make test && make lint
```

If all pass, GitHub Actions CI will pass.

---

## Docker Images
<!-- source: Dockerfile, verified: read file in full, date: 2026-07-18 -->

### Base Image

```dockerfile
FROM python:3.12-alpine
```

### Why Alpine?

- **Small**: ~40MB base vs ~160MB with debian
- **Final image**: ~150MB vs ~400MB
- **Build fast**: Fewer dependencies to install
- **Runtime small**: Less attack surface

### Build Optimization

**Layer 1**: Runtime libraries (libmagic, libffi)
```dockerfile
RUN apk add --no-cache libmagic libffi
```

**Layer 2**: Build tools (temporary, removed after pip)
```dockerfile
RUN apk add --no-cache --virtual .build-deps gcc musl-dev libffi-dev git && \
    pip install --no-cache-dir -r requirements.txt && \
    apk del .build-deps
```

**Layer 3**: Source code + scripts
```dockerfile
COPY src/ ./src/
COPY healthcheck.sh ./
```

**Layer 4**: Non-root user (UID 10001 = OpenCTI convention)
```dockerfile
RUN addgroup -S connector && \
    adduser -S -G connector -u 10001 connector && \
    chown -R connector:connector /opt/connector
USER connector
```

### Health Check

```dockerfile
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD ./healthcheck.sh
```

- **Check frequency**: Every 60 seconds
- **Timeout**: 5 seconds per check
- **Grace period**: 30 seconds (allow OpenCTI/RabbitMQ connection time)
- **Failure threshold**: 3 consecutive failed checks

---

## Version Management
<!-- source: src/requirements.txt, .env.example, __metadata__/connector_manifest.json, README.md (Installation → Requirements), .github/workflows/ci-tests-connectors.yml, verified: read src/requirements.txt, the workflow, .env.example and the manifest; fetched connectors-sdk/pyproject.toml at master and at the pinned commit (README not re-read), date: 2026-10-16 -->

### The Critical Rule

**pycti + connectors-sdk must use compatible versions**

Why?
- connectors-sdk pins `pycti==X` in its pyproject.toml
- `src/requirements.txt` pins connectors-sdk to a commit (not `@master`) and pycti to the version that commit declares, so what ships changes only when both lines are bumped together
- Mismatch → pip resolver conflict → Docker build failure

### How to Check Compatibility

```bash
# Check what connectors-sdk master requires (the pycti a bump would move to)
curl https://raw.githubusercontent.com/OpenCTI-Platform/connectors/master/connectors-sdk/pyproject.toml \
  | grep '"pycti=='

# Check local requirement
grep '^pycti' src/requirements.txt
```

### How CI Watches for Drift

`src/requirements.txt` pins `connectors-sdk` to a commit and `pycti` to the exact version that commit declares, so what ships changes only through a lockstep bump. The `Tests Connectors` workflow ([details](#tests-connectors-upstream-parity)) has one job for each question:

| Job | `pycti` under test | A red run means |
|---|---|---|
| `test` (every trigger) | the pin in `src/requirements.txt` (what ships) | A defect in this repo: failing tests, or a half-done bump. |
| `pycti-drift` (daily cron, manual runs) | the one `connectors-sdk@master` declares | Our code breaks on the newest pair. A lag without a break is only a warning. |

### Updating pycti

If connectors-sdk updates pycti, update these files together:

1. **src/requirements.txt** - Exact pin, together with the `connectors-sdk` commit that declares it
   ```
   pycti==<pycti version>
   connectors-sdk @ git+https://github.com/OpenCTI-Platform/connectors.git@<commit that declares that pycti>#subdirectory=connectors-sdk
   ```

2. **.env.example** - Platform version
   ```
   OPENCTI_VERSION=<pycti version>
   ```

3. **__metadata__/connector_manifest.json** - Support version
   ```json
   "support_version": ">=<pycti version>"
   ```

All three must be in sync for consistency.

---

## Secrets & Env
<!-- source: .github/workflows/*.yml (grepped for `secrets\.`), .gitignore, verified: grep across all workflow files, date: 2026-12-22 -->

CI uses three secrets; everything else the pipelines touch is either public or generated at runtime.

| Name | Purpose | Stored in |
|---|---|---|
| `GHCR_PUSH_TOKEN` | Authenticates the push to `ghcr.io` (image, signature, SBOM) and the GitHub Release creation in `release.yml`, and the tag push in `auto-tag.yml` (a tag pushed with `GITHUB_TOKEN` would not start `release.yml`) | GitHub Actions repository secret |
| `WHISPER_INTEGRATION_TEST_KEY` | A Whisper API key used only by `integration.yml` (passed to the smoke test as `WHISPER_API_KEY`). A key of its own, so the run does not spend the quota of a key people use. | GitHub Actions repository secret |
| `GITHUB_TOKEN` | Default Actions token; used in `gh-pr-check-conventions.yml` for `gh pr view` (linked-issue check) and to create the PR-title check run | Auto-provided by GitHub Actions per run — not a repo-configured secret |

No workflow reads `WHISPER_API_KEY` from the repository, an OpenCTI token, or any other value from `.env` / `config.yml` — those are strictly local/QA-stack concerns (`.env` and `config.yml` are both gitignored and never committed; only the placeholder-valued `.env.example` / `config.yml.sample` are committed). See [Local Development → Setup](#setup) here, and the `docs/DEVELOPMENT.md` Env Vars section, for the local/QA-stack variable list.

---

## Troubleshooting
<!-- source: .github/workflows/*.yml, .github/vclint-allowlist.txt, verified: read files + cross-checked against each job's steps, date: 2026-07-18 -->

### Format Job Fails

**Error**: `isort` or `black` check fails

**Fix**:
```bash
make format          # Auto-fixes
git add .
git commit -m "style: auto-format code"
git push
```

---

### Flake8 Job Fails

**Error**: `fatal syntax error` or `indentation error`

**Fix**:
```bash
flake8 --ignore=E,W .   # See which lines
# Fix manually, then re-run
```

---

### STIX-ID Linter Fails

**Error**: `no_generated_id_stix` - SDO missing pycti ID generation

**Fix**:
```python
# ❌ Wrong
identity = Identity(name="My Source")

# ✅ Correct
identity = Identity(
    id=pycti.Identity.generate_id(name="My Source"),
    name="My Source"
)
```

Check: `src/connector/converter_to_stix.py` for SDO/relationship/note construction.

---

### Test Job Fails

**Error**: pytest failure

**Fix**:
```bash
make test                          # Run all tests
pytest tests/test_connector.py -vv # Verbose output
# Look for assertion failures or exceptions
```

Common causes:
- Mock response shape changed
- STIX object construction incorrect
- Result parser logic error

---

### Docker Build Fails

**Error**: `Cannot install -r requirements.txt (line 4) and pycti==7.260626.0 because these package versions have conflicting dependencies`

**Root cause**: pycti version mismatch

**Fix**:
```bash
# Check connectors-sdk requirement
grep pycti src/requirements.txt

# Update to match connectors-sdk@master
curl https://raw.githubusercontent.com/OpenCTI-Platform/connectors/master/connectors-sdk/pyproject.toml | grep '"pycti'

# Update src/requirements.txt, .env.example, manifest
```

---

### Docker Build Fails: "fatal: Repository not found"

**Root cause**: git not available during pip install

**Check Dockerfile**:
```dockerfile
# Line 30 should include git in .build-deps
apk add --no-cache --virtual .build-deps gcc musl-dev libffi-dev git
```

---

### Connector Verified Linter Fails

**Error**: job `vclint` fails with "Non-allowlisted connector-linter errors found"

**Cause**: `connector-linter` found a Verified-Connector convention violation (`VCxxx`) that isn't already covered by `.github/vclint-allowlist.txt`.

**Fix**:
```bash
# Reproduce locally: stage the repo the way the job does, then run the linter
pip install 'git+https://github.com/OpenCTI-Platform/connectors.git@master#subdirectory=shared/tools/connector_linter'
mkdir -p /tmp/monorepo/internal-enrichment/whisper
rsync -a --exclude='.git' --exclude='.github' ./ /tmp/monorepo/internal-enrichment/whisper/
cd /tmp/monorepo && connector-linter check internal-enrichment/whisper --format github
```
Fix the underlying issue, or — if it's an intentional, already-understood deviation from upstream convention (like the two existing image-name entries) — add a new pattern to `.github/vclint-allowlist.txt` with a `# reason:` comment.

---

### Tests Connectors: `uv pip check` Fails

**Cause**: `pycti` and the `connectors-sdk` commit in `src/requirements.txt` disagree, because a lockstep bump was only half done.

**Fix**:
```bash
grep -E '^(pycti|connectors-sdk)' src/requirements.txt
# The pycti the pinned commit declares:
curl -fsSL "https://raw.githubusercontent.com/OpenCTI-Platform/connectors/<commit>/connectors-sdk/pyproject.toml" | grep pycti
```

### Tests Connectors: the Nightly Warns About the `pycti` Pin

**Cause**: OpenCTI released a newer `pycti`. The tests pass against it, so the bump is routine.

**Fix**: take the two values from the warning, follow [Updating pycti](#updating-pycti), then confirm with `gh workflow run "Tests Connectors" --ref develop`.

**Who sees a red scheduled run**: GitHub sends the failure notification of a scheduled run to the user who last changed the `cron` line in the workflow file; anyone else finds the run under Actions and on the latest `develop` commit. In a public repository GitHub also turns scheduled workflows off after 60 days without repository activity; if the daily runs stop appearing, re-enable the workflow under Actions → Tests Connectors.

---

### Unused Dependencies Job Flags a Package

**Error**: `$GITHUB_STEP_SUMMARY` lists `⚠ <pkg> is listed in src/requirements.txt but not imported in src` — **this never fails the build**, it's warning-only.

**Fix**: if the package is used under a different import name (e.g. `PyYAML` → `import yaml`), add it to `IGNORE_PKGS` in `.github/workflows/ci-unused-deps.yml`. If truly unused, remove it from `src/requirements.txt`.

---

### PR Blocked by "do not merge" Label

**Cause**: the PR carries a label literally named `do not merge` (`gh-do-not-merge-label.yml`).

**Fix**: remove the label from the PR.

---

### PR Conventions Checks Fail

**Error**: one of the three `gh-pr-check-conventions.yml` jobs is red

**Cause / Fix**:
- `check-signed-commits` (blocking): a commit in the PR isn't signed — sign it per GitHub's [commit-signing docs](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).
- `check-pr-title-convention` (blocking, skipped for `renovate[bot]`): PR title doesn't match `type(scope)!: subject (#123)` (types: `feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert`; the trailing `(#123)` issue reference is required unless the title contains `(deps)`) — rename the PR.
- `check-pr-issue` (**advisory only** here, `continue-on-error: true`): no linked issue found — link one with `Fixes #123` / `Closes #123` / `Resolves #123` in the PR description if you want the check green; it does not block merge in this repo.

---

## Release Process
<!-- source: .github/workflows/release.yml, pyproject.toml, verified: read release.yml + confirmed version field in pyproject.toml, date: 2026-07-18 -->

### Step-by-Step

1. Open a PR from `develop` (or a `chore/release-*` branch cut from it) into `main`. Bump `version` in `pyproject.toml` in it.
2. Put one label on the PR: `release:major`, `release:minor`, `release:patch`, or `release:skip` to merge without releasing. No label means patch.
3. Merge with a **merge commit**, so `main` and `develop` keep a shared history. This publishes the release: `auto-tag.yml` pushes the tag and `release.yml` runs.
4. Check the Release run is green, then replace the generated notes with a user-facing changelog: `gh release edit vX.Y.Z --notes-file notes.md`.
5. Verify the image: `make qa-up` with `WHISPER_CONNECTOR_VERSION=vX.Y.Z`.
6. Open a PR from `main` back into `develop` and merge it with a merge commit. The version bump exists only on `main` until then, and the next release PR would conflict on it.

### Prerelease

For release candidates, add a hyphen to version:

```bash
git tag -a v1.0.0-rc1 -m "Release candidate 1"
git push origin v1.0.0-rc1

# Release workflow:
# - Pushes image with :v1.0.0-rc1 only (no :latest tag)
# - Marks GitHub Release as prerelease (pre-release checkbox checked)
```

---

## Best Practices

1. **Always run `make lint && make test` before pushing**
   - Catches 95% of CI failures locally
   - Saves time and reduces noise

2. **Keep pycti + connectors-sdk synchronized**
   - Version mismatch = Docker build failure
   - Check when connectors-sdk updates

3. **Use dev stack for iteration, QA stack for validation**
   - Dev: Fast feedback loop during development
   - QA: Validate released image works in prod-like setup

4. **Tag releases with semantic versioning**
   - v1.0.0 (release)
   - v1.0.0-rc1 (prerelease)
   - Version determines `:latest` tag + prerelease flag

5. **Review GitHub Actions logs**
   - Detailed output from each job
   - Actionable error messages
   - Same commands work locally to reproduce

---

## Key Files
<!-- source: .github/workflows/, repo root listing, verified: read each workflow file + ls repo root (2026-07-18); re-read ci-tests-connectors.yml after its change, date: 2026-10-16 -->

| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | CI pipeline definition (format, flake8, STIX-ID lint, tests, docker build) |
| `.github/workflows/ci-connector-verified-linter.yml` | Upstream Verified-Linter parity check (`connector-linter`) |
| `.github/workflows/ci-tests-connectors.yml` | Upstream Tests-Connectors parity check of the shipped pins, plus a daily look ahead at the newest `pycti` |
| `.github/workflows/ci-unused-deps.yml` | `deptry` unused-dependency check (warning-only) |
| `.github/workflows/gh-do-not-merge-label.yml` | Blocks merge while a "do not merge" label is present |
| `.github/workflows/gh-pr-check-conventions.yml` | Signed-commit, linked-issue (advisory), PR-title convention checks |
| `.github/workflows/auto-tag.yml` | Pushes the next version tag when a PR merges into `main` |
| `.github/workflows/release.yml` | Release: image build, publish, signature, SBOM |
| `.github/dependabot.yml` | Weekly updates of the workflow action pins |
| `tools/next_version.py` | Next-version logic behind `auto-tag.yml` |
| `.github/vclint-allowlist.txt` | Documented, intentional connector-linter deviations |
| `Makefile` | Local development commands |
| `Dockerfile` | Container definition |
| `pyproject.toml` | Tool configuration (black, isort, pytest) + package version |
| `.flake8` | flake8 linting rules |
| `src/requirements.txt` | Python runtime dependencies (incl. `pycti` pin) |
| `requirements-dev.txt` | Lint/format toolchain (isort, black, flake8, pylint, astroid) |
| `tests/test-requirements.txt` | Test-runtime dependencies (pulls in `src/requirements.txt` + pytest + responses) |
| `docker-compose.base.yml` | Shared services (OpenCTI, ES, RabbitMQ, MinIO, worker) |
| `docker-compose.dev.yml` | Dev stack (build from source) |
| `docker-compose.qa.yml` | QA stack (published image) |
| `docker-compose.yml` | Connector-only snippet for an existing external OpenCTI deployment |
| `shared/pylint_plugins/` | Vendored STIX-ID validation |

---

## Resources

- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [Docker Compose Documentation](https://docs.docker.com/compose/)
- [pytest Documentation](https://docs.pytest.org/)
- [OpenCTI Connector Development](https://docs.opencti.io/latest/development/connectors)
