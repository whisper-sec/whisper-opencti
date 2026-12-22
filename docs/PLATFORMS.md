<!--
  Operational reference for the external platforms this project uses.
  One "## <Platform>" section per platform; edit freely — updates gap-fill
  missing or stale sections, and human-written content is preserved.
  SAFETY: this file is committed. Record env var NAMES only — never tokens,
  keys, or other secret values, in any section.
  Provenance convention: every platform section carries, directly under its
  heading, an HTML comment of the form
    source: <file/command/PR the claims came from>, verified: <how it was checked>, date: <YYYY-MM-DD>
  Update it whenever you change the section.
-->

# Platforms

Operational reference for every external platform this project runs on or integrates with. Architecture-level context (why the dependency exists, failure impact) lives in [docs/architecture.md](architecture.md) → External Dependencies; this doc is the "how to operate it" companion.

## GitHub
<!-- source: .github/workflows/release.yml, .github/workflows/ci-connector-verified-linter.yml, docker-compose.qa.yml, __metadata__/connector_manifest.json, ran `git remote -v`; verified: read workflow/compose/manifest files, ran `git remote -v`; date: 2026-07-18 -->

### Purpose

GitHub hosts whisper-opencti at `whisper-sec/whisper-opencti`: source control, code review, and every CI/CD workflow run here. Two more relationships extend beyond this one repo. GitHub Actions publishes the connector's runtime image to the GitHub Container Registry (GHCR) on each tagged release, and this connector is being ported upstream into the OpenCTI connector catalog through a fork-based PR workflow: changes land here first, then are applied under `internal-enrichment/whisper/` in a fork of `OpenCTI-Platform/connectors` and PR'd upstream per its CONTRIBUTING.md.

### Environments & IDs

| Context | URL / ID | Notes |
|---|---|---|
| This repo (origin) | https://github.com/whisper-sec/whisper-opencti | Default and integration branch `develop`. Changes reach `develop` and `main` through pull requests; no branch protection rule enforces it. |
| Fork remote | https://github.com/elakkuvan-r/connectors.git | Staging ground for upstream PRs (confirmed via `git remote -v`). |
| Upstream remote | https://github.com/OpenCTI-Platform/connectors.git | Canonical connectors monorepo; this connector's upstream home is `internal-enrichment/whisper/`. |
| Live smoke test | [.github/workflows/integration.yml](../.github/workflows/integration.yml) | Weekly (Mondays 06:00 UTC) and on demand. Needs the repository secret `WHISPER_INTEGRATION_TEST_KEY` (name only). See [docs/TESTING.md](TESTING.md). |
| GHCR image | `ghcr.io/whisper-sec/whisper-opencti` | Pushed by [.github/workflows/release.yml](../.github/workflows/release.yml) on `v*` tags; pulled by [docker-compose.qa.yml](../docker-compose.qa.yml) via `WHISPER_CONNECTOR_VERSION`. |
| Actions | https://github.com/whisper-sec/whisper-opencti/actions | Run history for the workflows below. |
| Packages | https://github.com/whisper-sec/whisper-opencti/pkgs/container/whisper-opencti | GHCR package page (already referenced in [docs/ci-cd-guide.md](ci-cd-guide.md)). |

### Access

- **CLI**: `git`, with three remotes configured - `origin` (this repo), `fork` (`elakkuvan-r/connectors`), `upstream` (`OpenCTI-Platform/connectors`). `gh` (GitHub CLI) is also available for PR and Actions inspection, authenticated with the operator's own GitHub account.
- **MCP**: not configured - no GitHub MCP server is defined in this repo (no `.mcp.json` found).
- **API**: GitHub REST/GraphQL via `gh api` for anything the CLI subcommands don't cover directly. CI's push to GHCR authenticates with the `GHCR_PUSH_TOKEN` repository secret (name only - see [release.yml](../.github/workflows/release.yml); the value is never committed).

### Common operations

```bash
# Check CI status for the current branch
gh run list --branch develop

# List the workflows configured for this repo
gh workflow list

# Release: label the develop -> main pull request, then merge it.
# auto-tag.yml creates the tag and release.yml publishes the image
# (full walkthrough in docs/ci-cd-guide.md).
gh pr edit <number> --add-label release:minor

# Validate a published GHCR image against a full local OpenCTI stack
make qa-up
```

### Escalation & links

- GitHub platform status: https://www.githubstatus.com
- CI failures: start at the failing job under Actions (URL above). [docs/ci-cd-guide.md](ci-cd-guide.md) maps each configured workflow (`auto-tag`, `ci`, `ci-connector-verified-linter`, `ci-tests-connectors`, `ci-unused-deps`, `gh-do-not-merge-label`, `gh-pr-check-conventions`, `integration`, `release`) to fixes.
- Catalog-conformance failures: the "Connector Verified Linter" job checks `__metadata__/connector_manifest.json` against upstream naming rules. Intentional deviations are recorded with reasons in [.github/vclint-allowlist.txt](../.github/vclint-allowlist.txt).
- Do not push to `develop` or `main` directly. Every change lands through a PR, and a merge into `main` publishes a release.

## Whisper API (WhisperGraph)
<!-- source: .env.example, src/connector/whisper_client.py, src/connector/settings.py, README.md, docs/qa-handoff.md, __metadata__/connector_manifest.json; verified: read implementation + config; date: 2026-12-22 -->

### Purpose

The connector's only outbound network dependency at runtime: every enrichment sends a few Cypher requests over HTTP to the Whisper graph API (a domain up to 10, an IPv4 address 8, an IPv6 address 7, an AS number 4, each against the key's quota) and turns the responses into a STIX bundle. The request and error mechanics live in [docs/architecture.md](architecture.md), External Dependencies; this section is the operational reference for reaching the API directly.

### Environments & IDs

| Environment | URL / ID | Notes |
|---|---|---|
| Default (dev, QA, and production template alike) | `https://graph.whisper.security` | [.env.example](../.env.example) `WHISPER_API_URL`. This repo does not define a separate staging URL - the same value ships as the working default for both compose stacks. |
| Cypher endpoint | `<WHISPER_API_URL>/api/query` | `CYPHER_PATH` in [whisper_client.py](../src/connector/whisper_client.py). |
| Vendor docs | https://www.whisper.security/docs/integrations/opencti/overview | `subscription_link` in [__metadata__/connector_manifest.json](../__metadata__/connector_manifest.json). API keys are created on the [API keys page](https://console.whisper.security/api-keys). |

(unverified) Whether Whisper Security offers a separate non-production endpoint for testing. Nothing in this repo references one; confirm with Whisper Security directly if a sandbox is needed.

### Access

- **API**: REST, a single endpoint - `POST <WHISPER_API_URL>/api/query`, JSON body `{"query": "<cypher>", "params": {}}`. The API takes no bound parameters, so values are inlined in the query. Auth via the `X-API-Key` header. Env var name: `WHISPER_API_KEY` (required, never logged, spaces and newlines around it are ignored). A key with characters a header cannot carry is reported without quoting it. Each request also sends `User-Agent: whisper-opencti/<version>`, `X-Whisper-Client` and `X-Whisper-Client-Version`.
- **CLI**: none shipped by this project. Use `curl` directly for manual checks (below).
- **MCP**: not configured in this repo.

### Common operations

```bash
# Manual Cypher query, mirroring what WhisperClient.execute_cypher sends
curl -sS -X POST "$WHISPER_API_URL/api/query" \
  -H "X-API-Key: $WHISPER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "MATCH (n:IPV4 {name: \"8.8.8.8\"})-[r:HAS_PTR]->(m:HOSTNAME) RETURN type(r) AS rel, m.name AS name LIMIT 10", "params": {}}'

# Read the key's quota (not charged)
curl -sS -X POST "$WHISPER_API_URL/api/query" \
  -H "X-API-Key: $WHISPER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "CALL whisper.quota()", "params": {}}'
```

### Escalation & links

- No public Whisper status page is referenced anywhere in this repo (unverified - ask Whisper Security if one exists).
- `docs/qa-handoff.md` TC-09 is the documented failure drill: block `graph.whisper.security` at the firewall and confirm the work item fails with `WhisperTransportError` after retries.
- Auth failures (`WhisperAuthError`, HTTP 401/403) are terminal until `WHISPER_API_KEY` is fixed. The enrichment fails and does not report "No Whisper data". The error taxonomy is in [docs/architecture.md](architecture.md), Module Map.
- Quota: the connector reads `whisper.quota()` first (not charged). A spent hourly or daily limit fails the work item with the limit and reset time. A low quota skips the least important lookups and says so on the status line. See TC-25 to TC-27 in `docs/qa-handoff.md`.
- Rate limiting (HTTP 429) retries up to 3 times honoring `Retry-After`. A `Retry-After` above 60 seconds is not waited for, on any status: a 429 counts as a spent quota and a 5xx as an outage (`whisper_client.py`).
- A plan without a data set (for example WHOIS contacts) answers 403 `not-entitled`, or an empty 200 with an advisory. The connector reports `not in the key's plan` and continues.
