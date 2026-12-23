<!--
  Testing reference. Edit freely — updates gap-fill missing or stale sections,
  and human-written content is preserved. Keep the top-level headings stable:
  tooling and reviewers locate policy by these headings.
  Commands listed here must match the Makefile — that is what actually runs;
  this doc explains and expands it.
  Provenance convention: every substantive section carries, directly under its
  heading, an HTML comment of the form
    source: <file/command/PR the claims came from>, verified: <how it was checked>, date: <YYYY-MM-DD>
  Update it whenever you change the section.
-->

# Testing

## Test Pyramid
<!-- source: pyproject.toml [tool.pytest.ini_options], tests/, tests/integration/smoke.py, .github/workflows/integration.yml, .github/workflows/ci.yml, .github/workflows/ci-tests-connectors.yml; verified: read config and workflows; date: 2026-12-22 -->

whisper-opencti has an automated unit layer, a weekly live smoke test, and a manual acceptance layer.

| Layer | Framework | Lives in | What belongs here |
|---|---|---|---|
| unit | pytest | `tests/test_*.py`, fixtures in [conftest.py](../tests/conftest.py) | One file per source module: `queries.py`, `result_parser.py`, `notes.py`, `lookups.py`, `catalog.py`, `converter_to_stix.py`, `whisper_client.py` and `brand_feed.py` (HTTP mocked with `responses`), `settings.py`, plus `test_connector.py` for the callback end to end with `helper` and `client` as test doubles, and `test_main.py`. No live network calls. |
| live smoke | plain script | [tests/integration/smoke.py](../tests/integration/smoke.py), run by [integration.yml](../.github/workflows/integration.yml) | Runs every production query once against the live graph and checks that each response still has the columns the connector reads, and that the key ones hold a value. A tripwire for a renamed key or a removed procedure. Not a regression suite. pytest does not collect it. |
| e2e | manual QA pass | [docs/qa-handoff.md](qa-handoff.md) + [docs/scenarios/](scenarios/) | A person runs `make qa-up` (pulls the published image) against a full OpenCTI stack and works through the TC-01 to TC-30 matrix by hand. Not a CI gate. |

`tests/test_smoke_checks.py` is the unit test of the smoke test itself: it checks that a renamed response key is reported by query name and key.

Count tests with `pytest --collect-only -q`. This document does not record a number, because it goes stale with every change.

CI runs the suite twice on the pins in `src/requirements.txt`. `ci.yml`'s `test` job runs plain `pytest` on Python 3.11 as one of five gating jobs. `ci-tests-connectors.yml` additionally runs it on Python 3.12 in an isolated `uv` environment, as OpenCTI's own CI does. Its daily `pycti-drift` job runs it once more against the newest `connectors-sdk` and `pycti`: a lag is a warning, a failing test is red.

### Live smoke test

The workflow runs weekly (Mondays 06:00 UTC) and on demand. It needs the repository secret `WHISPER_INTEGRATION_TEST_KEY`, a key of its own so the run never spends the quota of a key people use. Without the secret the job prints a warning and tests nothing. It installs the runtime requirements and runs `python -m tests.integration.smoke`. To run it locally:

```bash
WHISPER_API_KEY=<your key> python -m tests.integration.smoke
```

Each query prints `ok`, `FAILED` or `not in plan` (a plan without that data still answers correctly). A failure names the query and the response key that changed and exits `1`. It uses a handful of well-known seeds (a public DNS domain, its IPv4 and IPv6 addresses, and a large AS), so it spends about one request per query. It does not compare data.

## Commands
<!-- source: Makefile (`test:` target), pyproject.toml [tool.pytest.ini_options], tests/test-requirements.txt; verified: read files, ran commands locally; date: 2026-07-18 -->

`make test` is the canonical entry point. It assumes test dependencies are already installed - it does not install anything itself.

```bash
# One-time setup (per the Makefile's `test:` target comment)
pip install -r tests/test-requirements.txt

# Full suite
make test
# ...which is exactly:
pytest

# Single file
pytest tests/test_connector.py

# Single test
pytest tests/test_connector.py::test_name

# Filter by keyword
pytest -k "domain"

# Verbose output / shorter tracebacks
pytest -vv
pytest --tb=short
```

`pyproject.toml`'s `[tool.pytest.ini_options]` fixes `testpaths = ["tests"]`, `pythonpath = ["."]`, and `addopts = "-ra"` (short summary of everything except passes), so bare `pytest` run from the repo root is equivalent to `pytest tests`. The live smoke test has its own command (see the Test Pyramid above). The e2e pass is manual.

## Conventions & Naming
<!-- source: tests/test_queries.py and other tests/*.py; verified: read implementation; date: 2026-07-18 -->

- File naming: `tests/test_*.py`. Tests sit in a flat `tests/` directory rather than mirroring `src/connector/`'s package layout - one file per source module (`test_queries.py` for `queries.py`, `test_notes.py` for `notes.py`, and so on), plus `test_connector.py` for the callback and `test_main.py` for the entry point. The live smoke script is in `tests/integration/`.
- Test names read as a sentence describing behavior and expected outcome, not `test_1` or `test_happy_path`: a name that says what holds, for example `test_missing_node_level_never_prints_as_unknown`. No test classes anywhere - plain module-level functions throughout.
- Style is arrange-act-assert, usually with a short comment explaining why an assertion matters rather than restating the code. Exemplar, from [tests/test_queries.py](../tests/test_queries.py):

  ```python
  def test_missing_node_level_never_prints_as_unknown():
      row = {"verdictLevel": None, "feeds": [_feed("Feed A")]}
      content = notes.threat_evidence(row)
      assert "Feed A" in content
      assert "UNKNOWN" not in content
  ```

## Fixtures & Helpers
<!-- source: tests/conftest.py; verified: read implementation; date: 2026-12-22 -->

All shared fixtures live in [conftest.py](../tests/conftest.py):

- `helper` - a `MagicMock` standing in for `OpenCTIConnectorHelper`, with `stix2_create_bundle` wired to actually serialize the objects it's given, so a test can `json.loads` the call args and inspect the real bundle shape.
- `graph` - a `FakeGraph` that answers each graph lookup separately, so a test can give one lookup an answer or an error and leave the others alone.
- `client` - the `WhisperClient` mock behind `graph`, the injection seam `WhisperConnector(client=...)` accepts.
- `make_config` - a factory returning real `ConnectorSettings` instances, built through a `StubConnectorSettings` subclass that overrides SDK config loading. Tests get real Pydantic validation without touching env vars or `config.yml`. Keyword arguments override the `whisper:` block, and `make_config(connector_overrides={"max_tlp": "TLP:AMBER"})` the `connector:` block.
- `config` - convenience alias for `make_config()` with no overrides.
- `connector` - a fully wired `WhisperConnector(helper, config, client)` for end-to-end callback tests.
- `_v7_payload(...)` - a module-level helper (not a fixture) that builds the v7 `_process_message` callback dict, so every test constructs the same shape instead of hand-rolling it.

One thing this suite deliberately never mocks: STIX object construction itself. `test_converter_to_stix.py` asserts against real `stix2` objects and real `pycti.*.generate_id` output rather than a mocked mapper - that's what actually catches ID-generation regressions, the property the whole enrichment loop depends on for idempotency (see [docs/architecture.md](architecture.md), Layer & Boundary Rules). Only the Whisper HTTP boundary (`responses` library) and the OpenCTI side (`helper` mock) are test doubles.

## Coverage Targets
<!-- source: .github/workflows/ci-tests-connectors.yml, tests/test-requirements.txt; verified: read workflow file and tests/test-requirements.txt; date: 2026-10-16 -->

No numeric coverage threshold is configured anywhere in this repo. `ci-tests-connectors.yml`'s CI job does generate a coverage report (`pytest --cov --cov-append --cov-report=xml`), but nothing consumes it: there's no `--cov-fail-under` and no Codecov upload (dropped deliberately, per that workflow's header comment - there's no `CODECOV_TOKEN` in this repo).

No coverage tooling enforces a percentage gate, so coverage is judged qualitatively: every behavior in [docs/SPECIFICATIONS.md](SPECIFICATIONS.md) should trace to at least one test, and vice versa (that doc's own header states this as its audit contract). The module map in [docs/architecture.md](architecture.md) and the known limitations in [docs/qa-handoff.md](qa-handoff.md) are the other qualitative references.

## Flakiness Policy
<!-- source: tests/test-requirements.txt, .github/workflows/ci.yml, .github/workflows/ci-tests-connectors.yml; verified: read files - no rerun/retry plugin or quarantine mechanism present; date: 2026-07-18 -->

No flakiness-handling mechanism is configured. `tests/test-requirements.txt` pulls in only `pytest` and `responses` - no `pytest-rerunfailures` or similar - and neither `ci.yml` nor `ci-tests-connectors.yml` retries the test job on failure. That tracks with how the suite is built: every HTTP call goes through `responses` mocks, and nothing depends on wall-clock timing, so there's currently nothing that needs quarantining. If a flaky test does turn up, treat it as a bug - most likely an unmocked timing- or network-dependent path - and fix the root cause rather than adding a retry. See the Never-Weaken Rule below.

## Never-Weaken Rule

Tests are the spec's enforcement arm. To make a suite pass, never delete an assertion, widen a tolerance, mark a test skipped, or loosen a type/fixture — without first proving the *intended behavior* changed and updating SPECIFICATIONS.md in the same change. If a test fails, the choices are: fix the code, or (when behavior legitimately changed) update spec + test together and say so in the PR. Agents and reviewers treat silent assertion-weakening as a blocking finding.
<!-- Project-specific exceptions to this rule (rare) go here, each with a reason. -->

No project-specific exceptions exist today.
